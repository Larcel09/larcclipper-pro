#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::env;
use std::fs::{self, File};
use std::io::{self, BufReader, BufWriter, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::process::Command;
use zip::ZipArchive;

const APP_DATA_FOLDER: &str = "LarcClipperPro";
const INNER_APP_EXE: &str = "larcclipper-app.exe";
const COMMENT_PREFIX: &str = "larcclipper:";
const MAX_ARCHIVE_ENTRIES: usize = 25_000;
const MAX_EXTRACTED_BYTES: u64 = 2 * 1024 * 1024 * 1024; // 2 GiB safety ceiling
const COPY_BUF_SIZE: usize = 256 * 1024;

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

/// Read only the tail of a ZIP/SFX file to locate the End-of-Central-Directory (EOCD)
/// comment without parsing the entire Central Directory on warm launches.
fn read_zip_comment_fast(file: &mut File) -> Option<String> {
    const EOCD_SIG: [u8; 4] = [0x50, 0x4b, 0x05, 0x06];
    let file_len = file.metadata().ok()?.len();
    if file_len < 22 {
        return None;
    }
    for window in [4096u64, 65_557u64] {
        let read_len = file_len.min(window) as usize;
        let start = file_len - (read_len as u64);
        file.seek(SeekFrom::Start(start)).ok()?;
        let mut buf = vec![0u8; read_len];
        file.read_exact(&mut buf).ok()?;
        if buf.len() < 22 {
            continue;
        }
        for i in (0..=buf.len() - 22).rev() {
            if buf[i..i + 4] == EOCD_SIG {
                let comment_len = u16::from_le_bytes([buf[i + 20], buf[i + 21]]) as usize;
                let comment_start = i + 22;
                if comment_start + comment_len == buf.len() {
                    let raw = &buf[comment_start..comment_start + comment_len];
                    return Some(String::from_utf8_lossy(raw).trim().to_string());
                }
            }
        }
        if read_len as u64 == file_len {
            break;
        }
    }
    None
}

fn extract_archive_to_dir<R: Read + Seek>(
    archive: &mut ZipArchive<R>,
    staging_dir: &Path,
) -> Result<(), String> {
    if archive.len() > MAX_ARCHIVE_ENTRIES {
        return Err(format!(
            "Embedded runtime archive exceeds maximum allowed entry count ({}).",
            MAX_ARCHIVE_ENTRIES
        ));
    }

    let mut total_written: u64 = 0;
    let mut copy_buf = vec![0u8; COPY_BUF_SIZE];

    for i in 0..archive.len() {
        let mut entry = archive.by_index(i).map_err(|e| e.to_string())?;
        let Some(rel_path) = entry.enclosed_name() else {
            return Err(format!(
                "Refusing embedded runtime archive entry with unsafe path: {:?}",
                entry.name()
            ));
        };
        let out_path = staging_dir.join(rel_path);
        if entry.is_dir() {
            fs::create_dir_all(&out_path).map_err(|e| e.to_string())?;
        } else {
            if let Some(parent) = out_path.parent() {
                fs::create_dir_all(parent).map_err(|e| e.to_string())?;
            }
            let out_file = File::create(&out_path).map_err(|e| e.to_string())?;
            let mut writer = BufWriter::with_capacity(COPY_BUF_SIZE, out_file);
            loop {
                let n = entry.read(&mut copy_buf).map_err(|e| e.to_string())?;
                if n == 0 {
                    break;
                }
                total_written = total_written.saturating_add(n as u64);
                if total_written > MAX_EXTRACTED_BYTES {
                    return Err("Embedded runtime archive exceeds maximum extracted size.".into());
                }
                writer.write_all(&copy_buf[..n]).map_err(|e| e.to_string())?;
            }
            writer.flush().map_err(|e| e.to_string())?;
        }
    }
    Ok(())
}

fn cleanup_old_runtime_dirs(runtime_root: &Path, active_tag: &str) {
    if let Ok(entries) = fs::read_dir(runtime_root) {
        for ent in entries.flatten() {
            let Ok(ft) = ent.file_type() else {
                continue;
            };
            if ft.is_symlink() || !ft.is_dir() {
                continue;
            }
            let name = ent.file_name();
            let name_s = name.to_string_lossy();
            if name_s != active_tag && !name_s.contains(".extracting.") {
                let _ = fs::remove_dir_all(ent.path());
            }
        }
    }
}

fn resolve_tag_from_comment(comment: &str, self_exe: &Path) -> Result<String, String> {
    if let Some(rest) = comment.strip_prefix(COMMENT_PREFIX) {
        Ok(sanitize_tag(rest))
    } else {
        let meta = fs::metadata(self_exe).map_err(|e| e.to_string())?;
        Ok(sanitize_tag(&format!(
            "v{}-{}",
            env!("CARGO_PKG_VERSION"),
            meta.len()
        )))
    }
}

/// Extract the embedded SFX ZIP trailer from `self_exe` into a cached, version-tagged
/// directory under `runtime_root` and return `(inner_app_exe, active_tag)`.
fn ensure_runtime_extracted_with_tag(
    self_exe: &Path,
    runtime_root: &Path,
) -> Result<(PathBuf, String), String> {
    let mut file = File::open(self_exe)
        .map_err(|e| format!("Could not open executable '{}': {e}", self_exe.display()))?;

    // Warm-launch fast path: inspect only EOCD comment (last 4 KB) before parsing the full ZIP.
    if let Some(fast_comment) = read_zip_comment_fast(&mut file) {
        if let Ok(fast_tag) = resolve_tag_from_comment(&fast_comment, self_exe) {
            let target_dir = runtime_root.join(&fast_tag);
            if target_dir.parent() == Some(runtime_root) {
                let ready_stamp = target_dir.join(".ready");
                let inner_exe = target_dir.join(INNER_APP_EXE);
                if ready_stamp.is_file() && inner_exe.is_file() {
                    return Ok((inner_exe, fast_tag));
                }
            }
        }
    }

    file.seek(SeekFrom::Start(0)).map_err(|e| e.to_string())?;
    let buffered = BufReader::with_capacity(COPY_BUF_SIZE, file);
    let mut archive = ZipArchive::new(buffered).map_err(|e| {
        format!(
            "This LarcClipper Pro launcher does not contain an embedded runtime archive ({e})."
        )
    })?;

    let comment = String::from_utf8_lossy(archive.comment()).trim().to_string();
    let tag = resolve_tag_from_comment(&comment, self_exe)?;

    fs::create_dir_all(runtime_root).map_err(|e| e.to_string())?;
    let target_dir = runtime_root.join(&tag);
    if target_dir.parent() != Some(runtime_root) {
        return Err("Invalid runtime tag resolved outside runtime directory.".into());
    }
    let ready_stamp = target_dir.join(".ready");
    let inner_exe = target_dir.join(INNER_APP_EXE);

    if ready_stamp.is_file() && inner_exe.is_file() {
        return Ok((inner_exe, tag));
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
        return Ok((inner_exe, tag));
    }

    // Only clean up an incomplete/unready leftover target directory
    if target_dir.exists() && !ready_stamp.is_file() {
        let _ = fs::remove_dir_all(&target_dir);
    }

    if let Err(rename_err) = fs::rename(&staging_dir, &target_dir) {
        let _ = fs::remove_dir_all(&staging_dir);
        if ready_stamp.is_file() && inner_exe.is_file() {
            return Ok((inner_exe, tag));
        }
        return Err(format!("Failed activating runtime folder: {rename_err}"));
    }

    Ok((inner_exe, tag))
}

/// Extract the embedded SFX ZIP trailer from `self_exe` into a cached, version-tagged
/// directory under `runtime_root` and return the path to `larcclipper-app.exe`.
pub fn ensure_runtime_extracted(self_exe: &Path, runtime_root: &Path) -> Result<PathBuf, String> {
    let (inner_exe, tag) = ensure_runtime_extracted_with_tag(self_exe, runtime_root)?;
    cleanup_old_runtime_dirs(runtime_root, &tag);
    Ok(inner_exe)
}

fn sanitize_tag(raw: &str) -> String {
    let mut cleaned = String::with_capacity(raw.len().min(64));
    let mut prev_dot = false;
    for c in raw.chars() {
        if cleaned.len() >= 64 {
            break;
        }
        if c.is_ascii_alphanumeric() || c == '-' || c == '_' {
            cleaned.push(c);
            prev_dot = false;
        } else if c == '.' {
            if !prev_dot {
                cleaned.push('.');
                prev_dot = true;
            }
        } else {
            cleaned.push('-');
            prev_dot = false;
        }
    }
    let trimmed = cleaned.trim_matches(|c| c == '.' || c == '-' || c == '_');
    if trimmed.is_empty()
        || trimmed == "."
        || trimmed == ".."
        || trimmed.contains("..")
        || !trimmed.chars().next().is_some_and(|c| c.is_ascii_alphanumeric())
    {
        format!("v{}", env!("CARGO_PKG_VERSION"))
    } else {
        trimmed.to_string()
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
    let (app_exe, active_tag) = ensure_runtime_extracted_with_tag(&self_exe, &root)?;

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

    // Run best-effort old-version cleanup AFTER spawning the app so startup is never delayed.
    cleanup_old_runtime_dirs(&root, &active_tag);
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

    #[test]
    fn sanitize_tag_blocks_path_traversal_and_zipslip_fails_closed() {
        for bad in ["..", ".", "../..", ".../", ".hidden", "---", ""] {
            let safe = sanitize_tag(bad);
            assert!(!safe.contains(".."), "Unsafe tag from {bad:?}: {safe:?}");
            assert_ne!(safe, ".");
            assert_ne!(safe, "..");
            assert!(safe.chars().next().unwrap().is_ascii_alphanumeric());
        }
        assert_eq!(sanitize_tag("v0.5.5-abc123"), "v0.5.5-abc123");

        // ZipSlip entry must fail closed and leave no files outside staging
        let tmp = env::temp_dir().join(format!(
            "larc_zipslip_{}_{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(&tmp).unwrap();
        let bad_sfx = tmp.join("Evil.exe");
        {
            let mut cursor = io::Cursor::new(Vec::new());
            {
                let mut zw = ZipWriter::new(&mut cursor);
                zw.set_comment("larcclipper:..");
                let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Stored);
                zw.start_file("../escaped.txt", opts).unwrap();
                zw.write_all(b"PWNED").unwrap();
                zw.finish().unwrap();
            }
            fs::write(&bad_sfx, cursor.into_inner()).unwrap();
        }
        let runtime_root = tmp.join("runtime");
        assert!(ensure_runtime_extracted(&bad_sfx, &runtime_root).is_err());
        assert!(!tmp.join("escaped.txt").exists());
        let _ = fs::remove_dir_all(&tmp);
    }
}
