use std::fs;
use std::path::PathBuf;
use tokio::process::Command;

use crate::models::BinaryStatus;

#[cfg(windows)]
pub const CREATE_NO_WINDOW: u32 = 0x0800_0000;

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

/// Returns the target directory where portable on-demand dependencies are downloaded & updated.
/// Prefers `<exe_dir>/binaries/` so a portable `.exe` keeps all tools self-contained next to itself;
/// falls back to `%LOCALAPPDATA%/LarcClipperPro/bin/` if `<exe_dir>` is read-only (e.g. Program Files).
pub fn portable_binaries_dir() -> PathBuf {
    if let Ok(curr) = std::env::current_exe() {
        if let Some(dir) = curr.parent() {
            let candidate = dir.join("binaries");
            if is_dir_writable(&candidate) {
                return candidate;
            }
        }
    }

    let fallback = dirs::data_local_dir()
        .unwrap_or_else(|| PathBuf::from("."))
        .join("LarcClipperPro")
        .join("bin");
    let _ = fs::create_dir_all(&fallback);
    fallback
}

fn is_dir_writable(dir: &PathBuf) -> bool {
    if fs::create_dir_all(dir).is_err() {
        return false;
    }
    let probe = dir.join(".write_probe");
    if fs::write(&probe, b"ok").is_ok() {
        let _ = fs::remove_file(&probe);
        true
    } else {
        false
    }
}

/// Resolves a standalone binary (`yt-dlp`, `ffmpeg`, `ffprobe`, `deno`, `whisper-cli`) along with its source:
/// 1. Portable `binaries/` next to our desktop executable
/// 2. AppData `LarcClipperPro/bin/`
/// 3. System PATH
pub fn resolve_binary_with_source(name: &str) -> Option<(PathBuf, &'static str)> {
    let exe_name = exe_filename(name);

    if let Ok(curr) = std::env::current_exe() {
        if let Some(dir) = curr.parent() {
            for rel in [
                dir.join("binaries").join(&exe_name),
                dir.join("bin").join(&exe_name),
                dir.join("ffmpeg").join(&exe_name),
                dir.join(&exe_name),
            ] {
                if rel.is_file() {
                    return Some((rel, "portable"));
                }
            }
        }
    }

    if let Some(local) = dirs::data_local_dir() {
        let app_bin = local.join("LarcClipperPro").join("bin").join(&exe_name);
        if app_bin.is_file() {
            return Some((app_bin, "appdata"));
        }
    }

    if let Ok(path_var) = std::env::var("PATH") {
        for folder in std::env::split_paths(&path_var) {
            let cand = folder.join(&exe_name);
            if cand.is_file() {
                return Some((cand, "path"));
            }
        }
    }
    None
}

pub fn resolve_binary(name: &str) -> Option<PathBuf> {
    resolve_binary_with_source(name).map(|(p, _)| p)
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

    let version = match cmd.output().await {
        Ok(out) => {
            let stdout = String::from_utf8_lossy(&out.stdout);
            let stderr = String::from_utf8_lossy(&out.stderr);
            let raw = if !stdout.trim().is_empty() {
                stdout.as_ref()
            } else {
                stderr.as_ref()
            };
            raw.lines()
                .find(|l| !l.trim().is_empty())
                .map(|l| l.trim().chars().take(72).collect())
        }
        Err(_) => None,
    };

    BinaryStatus {
        name: name.to_string(),
        available: true,
        path: Some(path.to_string_lossy().into_owned()),
        version,
        source: source.to_string(),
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
