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

/// Resolve a standalone binary (`yt-dlp`, `ffmpeg`, `ffprobe`, `deno`, `whisper-cli`):
/// 1. Check bundled `binaries/` next to our desktop executable
/// 2. Check AppData `LarcClipperPro/bin/`
/// 3. Fall back to system PATH
pub fn resolve_binary(name: &str) -> Option<PathBuf> {
    let exe_name = if cfg!(windows) && !name.ends_with(".exe") {
        format!("{name}.exe")
    } else {
        name.to_string()
    };

    if let Ok(curr) = std::env::current_exe() {
        if let Some(dir) = curr.parent() {
            for rel in [
                dir.join("binaries").join(&exe_name),
                dir.join("bin").join(&exe_name),
                dir.join("ffmpeg").join(&exe_name),
                dir.join(&exe_name),
            ] {
                if rel.is_file() {
                    return Some(rel);
                }
            }
        }
    }

    if let Some(local) = dirs::data_local_dir() {
        let app_bin = local.join("LarcClipperPro").join("bin").join(&exe_name);
        if app_bin.is_file() {
            return Some(app_bin);
        }
    }

    if let Ok(path_var) = std::env::var("PATH") {
        for folder in std::env::split_paths(&path_var) {
            let cand = folder.join(&exe_name);
            if cand.is_file() {
                return Some(cand);
            }
        }
    }
    None
}

async fn probe_single(name: &str, version_arg: &str) -> BinaryStatus {
    let Some(path) = resolve_binary(name) else {
        return BinaryStatus {
            name: name.to_string(),
            available: false,
            path: None,
            version: None,
        };
    };

    let mut cmd = Command::new(&path);
    cmd.arg(version_arg);
    configure_hidden_command(&mut cmd);

    let version = match cmd.output().await {
        Ok(out) if out.status.success() => {
            let stdout = String::from_utf8_lossy(&out.stdout);
            stdout.lines().next().map(|l| l.trim().to_string())
        }
        _ => None,
    };

    BinaryStatus {
        name: name.to_string(),
        available: true,
        path: Some(path.to_string_lossy().into_owned()),
        version,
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
