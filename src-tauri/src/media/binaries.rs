use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{OnceLock, RwLock};
use tokio::process::Command;

use crate::models::BinaryStatus;

#[cfg(windows)]
pub const CREATE_NO_WINDOW: u32 = 0x0800_0000;

static CUSTOM_BINARIES_DIR: OnceLock<RwLock<Option<PathBuf>>> = OnceLock::new();

fn custom_dir_slot() -> &'static RwLock<Option<PathBuf>> {
    CUSTOM_BINARIES_DIR.get_or_init(|| RwLock::new(None))
}

pub fn configure_hidden_command(cmd: &mut Command) {
    #[cfg(windows)]
    {
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
}

pub fn exe_filename(name: &str) -> String {
    if cfg!(windows) && !name.ends_with(".exe") {
        format!("{name}.exe")
    } else {
        name.to_string()
    }
}

/// Default managed binaries directory inside the current OS user's local app data:
/// - Windows: `%LOCALAPPDATA%\LarcClipperPro\bin`
/// - macOS: `~/Library/Application Support/LarcClipperPro/bin`
/// - Linux: `~/.local/share/LarcClipperPro/bin`
/// Never creates files inside the project folder or extracted download directory.
pub fn default_binaries_dir() -> PathBuf {
    let dir = dirs::data_local_dir()
        .unwrap_or_else(|| PathBuf::from("."))
        .join("LarcClipperPro")
        .join("bin");
    let _ = fs::create_dir_all(&dir);
    dir
}

/// Sets or clears a custom managed binaries directory (persisted in SQLite settings).
pub fn set_custom_binaries_dir(custom: Option<PathBuf>) {
    if let Ok(mut guard) = custom_dir_slot().write() {
        *guard = custom.filter(|p| !p.as_os_str().is_empty());
    }
}

/// Returns the active managed directory where LarcClipper Pro stores downloaded dependencies.
pub fn managed_binaries_dir() -> PathBuf {
    if let Ok(guard) = custom_dir_slot().read() {
        if let Some(ref custom) = *guard {
            let _ = fs::create_dir_all(custom);
            return custom.clone();
        }
    }
    default_binaries_dir()
}

/// Backward-compatible alias used by downloader and commands.
pub fn portable_binaries_dir() -> PathBuf {
    managed_binaries_dir()
}

/// Resolves a managed dependency strictly inside LarcClipper Pro's configured binaries folder.
/// Does NOT silently accept arbitrary/broken shims from system PATH so Dependencies status
/// always reflects genuine managed installations downloaded via the app.
pub fn resolve_managed_binary_in(dir: &Path, name: &str) -> Option<PathBuf> {
    let exe_name = exe_filename(name);
    let direct = dir.join(&exe_name);
    if direct.is_file() {
        return Some(direct);
    }
    None
}

pub fn resolve_binary_with_source(name: &str) -> Option<(PathBuf, &'static str)> {
    let bin_dir = managed_binaries_dir();
    if let Some(found) = resolve_managed_binary_in(&bin_dir, name) {
        return Some((found, "managed"));
    }
    None
}

pub fn resolve_binary(name: &str) -> Option<PathBuf> {
    resolve_binary_with_source(name).map(|(p, _)| p)
}

fn format_detected_version(name: &str, raw: &str) -> Option<String> {
    let first_line = raw.lines().find(|l| !l.trim().is_empty())?.trim();
    match name {
        "ffmpeg" | "ffprobe" => {
            // e.g. "ffmpeg version N-118900-g... Copyright ..." -> "N-118900-g..."
            if let Some(rest) = first_line.strip_prefix(&format!("{name} version ")) {
                let tok = rest.split_whitespace().next().unwrap_or(rest);
                return Some(tok.chars().take(40).collect());
            }
            Some(first_line.chars().take(48).collect())
        }
        "deno" => {
            // e.g. "deno 2.3.1 (stable, release, ...)" -> "2.3.1"
            let tok = first_line
                .strip_prefix("deno ")
                .and_then(|r| r.split_whitespace().next())
                .unwrap_or(first_line);
            Some(tok.chars().take(36).collect())
        }
        "whisper-cli" => {
            if first_line.to_lowercase().contains("usage") {
                Some("whisper.cpp CLI".into())
            } else {
                Some(first_line.chars().take(48).collect())
            }
        }
        _ => Some(first_line.chars().take(48).collect()),
    }
}

async fn probe_single(name: &str, version_arg: &str) -> BinaryStatus {
    let Some((path, source)) = resolve_binary_with_source(name) else {
        return BinaryStatus {
            name: name.to_string(),
            available: false,
            path: None,
            version: None,
            source: "missing".to_string(),
        };
    };

    let mut cmd = Command::new(&path);
    cmd.arg(version_arg);
    configure_hidden_command(&mut cmd);

    match cmd.output().await {
        Ok(out) => {
            let stdout = String::from_utf8_lossy(&out.stdout);
            let stderr = String::from_utf8_lossy(&out.stderr);
            let raw = if !stdout.trim().is_empty() {
                stdout.as_ref()
            } else {
                stderr.as_ref()
            };

            let valid_exec = if name == "whisper-cli" {
                out.status.success() || raw.to_lowercase().contains("usage:")
            } else {
                out.status.success() && !raw.trim().is_empty()
            };

            if valid_exec {
                BinaryStatus {
                    name: name.to_string(),
                    available: true,
                    path: Some(path.to_string_lossy().into_owned()),
                    version: format_detected_version(name, raw),
                    source: source.to_string(),
                }
            } else {
                BinaryStatus {
                    name: name.to_string(),
                    available: false,
                    path: Some(path.to_string_lossy().into_owned()),
                    version: None,
                    source: "broken".to_string(),
                }
            }
        }
        Err(_) => BinaryStatus {
            name: name.to_string(),
            available: false,
            path: Some(path.to_string_lossy().into_owned()),
            version: None,
            source: "broken".to_string(),
        },
    }
}

pub async fn probe_all_binaries() -> Vec<BinaryStatus> {
    vec![
        probe_single("yt-dlp", "--version").await,
        probe_single("ffmpeg", "-version").await,
        probe_single("ffprobe", "-version").await,
        probe_single("deno", "--version").await,
        probe_single("whisper-cli", "--help").await,
    ]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn managed_resolution_only_uses_managed_dir_not_system_path() {
        let empty_dir =
            std::env::temp_dir().join(format!("larc_bin_empty_{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&empty_dir).unwrap();

        // Even if yt-dlp exists in system PATH, an empty managed dir must report None
        assert!(resolve_managed_binary_in(&empty_dir, "yt-dlp").is_none());

        let fake_exe = empty_dir.join(exe_filename("yt-dlp"));
        fs::write(&fake_exe, b"stub").unwrap();
        assert_eq!(resolve_managed_binary_in(&empty_dir, "yt-dlp"), Some(fake_exe));

        let _ = fs::remove_dir_all(&empty_dir);
    }

    #[test]
    fn formats_clean_version_strings() {
        assert_eq!(
            format_detected_version("ffmpeg", "ffmpeg version N-119000-gabc Copyright (c) 2000"),
            Some("N-119000-gabc".into())
        );
        assert_eq!(
            format_detected_version("deno", "deno 2.3.1 (stable, release, x86_64-pc-windows-msvc)"),
            Some("2.3.1".into())
        );
        assert_eq!(
            format_detected_version("whisper-cli", "usage: whisper-cli [options] file0"),
            Some("whisper.cpp CLI".into())
        );
    }
}
