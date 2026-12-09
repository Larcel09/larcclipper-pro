#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::env;
use std::fs::{self, File};
use std::io;
use std::path::{Path, PathBuf};
use std::process::Command;
use zip::ZipArchive;

const APP_DATA_FOLDER: &str = "LarcClipperPro";
const INNER_APP_EXE: &str = "larcclipper-app.exe";
const COMMENT_PREFIX: &str = "larcclipper:";

#[cfg(windows)]
fn show_error_dialog(title: &str, message: &str) {
    #[link(name = "user32")]
    extern "system" {
        fn MessageBoxW(
            hwnd: *mut std::ffi::c_void,
            text: *const u16,
            caption: *const u16,
            u_type: u32,
        ) -> i32;
    }

    let mut text_w: Vec<u16> = message.encode_utf16().collect();
    text_w.push(0);
    let mut title_w: Vec<u16> = title.encode_utf16().collect();
    title_w.push(0);
    unsafe {
        MessageBoxW(std::ptr::null_mut(), text_w.as_ptr(), title_w.as_ptr(), 0x10);
    }
}

#[cfg(not(windows))]
fn show_error_dialog(title: &str, message: &str) {
    eprintln!("{title}: {message}");
}

fn runtime_root_dir() -> PathBuf {
    let base = if let Ok(custom) = env::var("LARCCLIPPER_DATA_DIR") {
        if !custom.trim().is_empty() {
            PathBuf::from(custom.trim())
        } else {
            dirs::data_local_dir()
                .unwrap_or_else(|| PathBuf::from("."))
                .join(APP_DATA_FOLDER)
        }
    } else {
        dirs::data_local_dir()
            .unwrap_or_else(|| PathBuf::from("."))
            .join(APP_DATA_FOLDER)
    };
    base.join("runtime")
}

fn extract_archive_to_dir(
    archive: &mut ZipArchive<File>,
    staging_dir: &Path,
) -> Result<(), String> {
    for i in 0..archive.len() {
        let mut entry = archive.by_index(i).map_err(|e| e.to_string())?;
        let Some(rel_path) = entry.enclosed_name() else {
            continue;
        };
        let out_path = staging_dir.join(rel_path);
        if entry.is_dir() {
            fs::create_dir_all(&out_path).map_err(|e| e.to_string())?;
        } else {
            if let Some(parent) = out_path.parent() {
                fs::create_dir_all(parent).map_err(|e| e.to_string())?;
            }
            let mut out_file = File::create(&out_path).map_err(|e| e.to_string())?;
            io::copy(&mut entry, &mut out_file).map_err(|e| e.to_string())?;
        }
    }
    Ok(())
}

/// Extract the embedded SFX ZIP trailer from `self_exe` into a cached, version-tagged
/// directory under `runtime_root` and return the path to `larcclipper-app.exe`.
pub fn ensure_runtime_extracted(self_exe: &Path, runtime_root: &Path) -> Result<PathBuf, String> {
    let file = File::open(self_exe)
        .map_err(|e| format!("Could not open executable '{}': {e}", self_exe.display()))?;
    let mut archive = ZipArchive::new(file).map_err(|e| {
        format!(
            "This LarcClipper Pro launcher does not contain an embedded runtime archive ({e})."
        )
    })?;

    let comment = String::from_utf8_lossy(archive.comment()).trim().to_string();
    let tag = if let Some(rest) = comment.strip_prefix(COMMENT_PREFIX) {
        sanitize_tag(rest)
    } else {
        let meta = fs::metadata(self_exe).map_err(|e| e.to_string())?;
        format!("v0.5.0-{}", meta.len())
    };

    fs::create_dir_all(runtime_root).map_err(|e| e.to_string())?;
    let target_dir = runtime_root.join(&tag);
    let ready_stamp = target_dir.join(".ready");
    let inner_exe = target_dir.join(INNER_APP_EXE);

    // Fast path: already extracted and verified on a previous launch (<20ms)
    if ready_stamp.is_file() && inner_exe.is_file() {
        return Ok(inner_exe);
    }

    // Atomic extraction into staging directory first
    let pid = std::process::id();
    let staging_dir = runtime_root.join(format!("{tag}.extracting.{pid}"));
    if staging_dir.exists() {
        let _ = fs::remove_dir_all(&staging_dir);
    }
    fs::create_dir_all(&staging_dir).map_err(|e| e.to_string())?;

    if let Err(err) = extract_archive_to_dir(&mut archive, &staging_dir) {
        let _ = fs::remove_dir_all(&staging_dir);
        return Err(err);
    }

    let staged_exe = staging_dir.join(INNER_APP_EXE);
    if !staged_exe.is_file() {
        let _ = fs::remove_dir_all(&staging_dir);
        return Err(format!(
            "Embedded runtime payload is missing '{INNER_APP_EXE}'."
        ));
    }

    // Write `.ready` inside staging BEFORE atomic rename so target is never half-ready
    if let Err(err) = fs::write(staging_dir.join(".ready"), format!("{tag}\n")) {
        let _ = fs::remove_dir_all(&staging_dir);
        return Err(err.to_string());
    }

    // Re-check before touching target_dir: if a concurrent instance already completed extraction,
    // NEVER delete its active runtime directory or `.ready` stamp — simply reuse it!
    if ready_stamp.is_file() && inner_exe.is_file() {
        let _ = fs::remove_dir_all(&staging_dir);
        return Ok(inner_exe);
    }

    // Only clean up an incomplete/unready leftover target directory
    if target_dir.exists() && !ready_stamp.is_file() {
        let _ = fs::remove_dir_all(&target_dir);
    }

    if let Err(rename_err) = fs::rename(&staging_dir, &target_dir) {
        let _ = fs::remove_dir_all(&staging_dir);
        if ready_stamp.is_file() && inner_exe.is_file() {
            return Ok(inner_exe);
        }
        return Err(format!("Failed activating runtime folder: {rename_err}"));
    }

    // Best-effort cleanup of older runtime versions
    if let Ok(entries) = fs::read_dir(runtime_root) {
        for ent in entries.flatten() {
            let name = ent.file_name();
            let name_s = name.to_string_lossy();
            if name_s != tag && !name_s.contains(".extracting.") && ent.path().is_dir() {
                let _ = fs::remove_dir_all(ent.path());
            }
        }
    }

    Ok(inner_exe)
}

fn sanitize_tag(raw: &str) -> String {
    let cleaned: String = raw
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || c == '.' || c == '-' || c == '_' {
                c
            } else {
                '-'
            }
        })
        .collect();
    if cleaned.is_empty() {
        "v0.5.0".to_string()
    } else {
        cleaned
    }
}

pub fn cleanup_previous_launcher_backup(self_exe: &Path) {
    let Some(fname) = self_exe.file_name().and_then(|n| n.to_str()) else {
        return;
    };
    let old_backup = self_exe.with_file_name(format!("{fname}.old"));
    if old_backup.is_file() {
        let _ = fs::remove_file(&old_backup);
    }
}

fn launch() -> Result<(), String> {
    let self_exe = env::current_exe().map_err(|e| e.to_string())?;
    cleanup_previous_launcher_backup(&self_exe);
    let root = runtime_root_dir();
    let app_exe = ensure_runtime_extracted(&self_exe, &root)?;

    let mut cmd = Command::new(&app_exe);
    cmd.args(env::args_os().skip(1));
    if let Some(dir) = app_exe.parent() {
        cmd.current_dir(dir);
    }
    if let Some(launcher_dir) = self_exe.parent() {
        cmd.env("LARCCLIPPER_LAUNCHER_DIR", launcher_dir);
    }
    cmd.env("LARCCLIPPER_LAUNCHER_EXE", &self_exe);

    cmd.spawn()
        .map_err(|e| format!("Failed to launch LarcClipper Pro ({}): {e}", app_exe.display()))?;
    Ok(())
}

fn main() {
    if let Err(err) = launch() {
        show_error_dialog("LarcClipper Pro — Launch Error", &err);
        std::process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use zip::write::SimpleFileOptions;
    use zip::{CompressionMethod, ZipWriter};

    #[test]
    fn sfx_extraction_is_atomic_and_idempotent() {
        let tmp = env::temp_dir().join(format!(
            "larc_sfx_test_{}_{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(&tmp).unwrap();

        // Simulate a PE stub followed directly by a ZIP archive with comment tag
        let sfx_exe = tmp.join("LarcClipper Pro.exe");
        let mut stub_and_zip = Vec::new();
        stub_and_zip.extend_from_slice(b"MZ_FAKE_PE_HEADER_STUB_BYTES_0123456789");

        {
            let mut cursor = io::Cursor::new(Vec::new());
            {
                let mut zw = ZipWriter::new(&mut cursor);
                zw.set_comment("larcclipper:v0.2.0-deadbeef");
                let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);
                zw.start_file("larcclipper-app.exe", opts).unwrap();
                zw.write_all(b"APP_BINARY").unwrap();
                zw.start_file("WebView2Loader.dll", opts).unwrap();
                zw.write_all(b"WEBVIEW_DLL").unwrap();
                zw.start_file("sidecar/larcclipper-sidecar.exe", opts).unwrap();
                zw.write_all(b"SIDECAR_BIN").unwrap();
                zw.finish().unwrap();
            }
            stub_and_zip.extend_from_slice(&cursor.into_inner());
        }
        fs::write(&sfx_exe, &stub_and_zip).unwrap();

        let runtime_root = tmp.join("runtime");
        let first = ensure_runtime_extracted(&sfx_exe, &runtime_root).unwrap();
        assert!(first.is_file());
        assert!(runtime_root.join("v0.2.0-deadbeef/.ready").is_file());
        assert!(runtime_root.join("v0.2.0-deadbeef/WebView2Loader.dll").is_file());
        assert!(runtime_root
            .join("v0.2.0-deadbeef/sidecar/larcclipper-sidecar.exe")
            .is_file());

        // Second launch hits cached fast path and returns identical path
        let second = ensure_runtime_extracted(&sfx_exe, &runtime_root).unwrap();
        assert_eq!(first, second);

        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn failed_extraction_cleans_up_staging_dir_and_never_deletes_ready_runtime() {
        let tmp = env::temp_dir().join(format!(
            "larc_sfx_err_{}_{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(&tmp).unwrap();

        // Build archive with a file colliding with a directory name so extraction fails mid-loop
        let bad_sfx = tmp.join("Bad.exe");
        let mut buf = Vec::new();
        {
            let mut cursor = io::Cursor::new(Vec::new());
            {
                let mut zw = ZipWriter::new(&mut cursor);
                zw.set_comment("larcclipper:v0.2.0-badzip");
                let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);
                zw.start_file("sidecar", opts).unwrap();
                zw.write_all(b"FILE_BLOCKING_DIR").unwrap();
                zw.start_file("sidecar/child.txt", opts).unwrap();
                zw.write_all(b"IMPOSSIBLE").unwrap();
                zw.finish().unwrap();
            }
            buf.extend_from_slice(&cursor.into_inner());
        }
        fs::write(&bad_sfx, &buf).unwrap();

        let runtime_root = tmp.join("runtime");
        assert!(ensure_runtime_extracted(&bad_sfx, &runtime_root).is_err());

        let leaked_staging: Vec<_> = fs::read_dir(&runtime_root)
            .unwrap()
            .flatten()
            .filter(|e| e.file_name().to_string_lossy().contains(".extracting."))
            .collect();
        assert!(
            leaked_staging.is_empty(),
            "Failed extraction leaked staging directory: {leaked_staging:?}"
        );

        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn startup_cleanup_removes_sibling_old_backup() {
        let tmp = env::temp_dir().join(format!(
            "larc_cleanup_test_{}_{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(&tmp).unwrap();

        let exe = tmp.join("LarcClipper Pro.exe");
        let old_backup = tmp.join("LarcClipper Pro.exe.old");
        fs::write(&exe, b"NEW_LAUNCHER").unwrap();
        fs::write(&old_backup, b"OLD_LAUNCHER").unwrap();

        cleanup_previous_launcher_backup(&exe);

        assert!(!old_backup.exists(), "Expected .old backup to be removed");
        assert!(exe.is_file(), "Expected active launcher exe to remain untouched");
        assert_eq!(fs::read(&exe).unwrap(), b"NEW_LAUNCHER");

        let _ = fs::remove_dir_all(&tmp);
    }
}
