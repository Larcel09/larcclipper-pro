use std::collections::HashMap;
use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};

use tokio::io::{AsyncBufReadExt, BufReader};
use tokio::process::Command;
use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, ZipWriter};

use crate::error::{StudioError, StudioResult};
use crate::media::binaries::{configure_hidden_command, resolve_binary};
use crate::video::reframe::{build_render_command_args, ClipRenderSpec};

/// Tracks active render jobs so the user can cancel any job immediately from the Queue Drawer.
#[derive(Default)]
pub struct ActiveRenderRegistry {
    flags: Mutex<HashMap<String, Arc<AtomicBool>>>,
}

impl ActiveRenderRegistry {
    pub fn register(&self, job_id: &str) -> Arc<AtomicBool> {
        let flag = Arc::new(AtomicBool::new(false));
        let mut map = self.flags.lock().expect("render registry poisoned");
        map.insert(job_id.to_string(), Arc::clone(&flag));
        flag
    }

    pub fn cancel(&self, job_id: &str) -> bool {
        let map = self.flags.lock().expect("render registry poisoned");
        if let Some(flag) = map.get(job_id) {
            flag.store(true, Ordering::SeqCst);
            return true;
        }
        false
    }

    pub fn unregister(&self, job_id: &str) {
        let mut map = self.flags.lock().expect("render registry poisoned");
        map.remove(job_id);
    }
}

/// Parses FFmpeg `-progress pipe:1` timing lines (`out_time_us=...` or `out_time_ms=...`) into seconds.
pub fn parse_ffmpeg_out_time_secs(line: &str) -> Option<f64> {
    let trimmed = line.trim();
    if let Some(val) = trimmed.strip_prefix("out_time_us=") {
        return val.trim().parse::<f64>().ok().map(|us| us / 1_000_000.0);
    }
    if let Some(val) = trimmed.strip_prefix("out_time_ms=") {
        // Note: FFmpeg historically outputs microseconds under out_time_ms too
        return val.trim().parse::<f64>().ok().map(|us| us / 1_000_000.0);
    }
    None
}

/// Probes whether an input video contains at least one audio stream via `ffprobe`.
/// Defaults to `true` if `ffprobe` is unavailable so audio is never silently dropped.
pub async fn probe_has_audio_stream(video_path: &Path) -> bool {
    let Some(ffprobe) = resolve_binary("ffprobe") else {
        return true;
    };
    let mut cmd = Command::new(ffprobe);
    cmd.args([
        "-v",
        "error",
        "-select_streams",
        "a:0",
        "-show_entries",
        "stream=codec_type",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
    ])
    .arg(video_path);
    configure_hidden_command(&mut cmd);
    match cmd.output().await {
        Ok(out) if out.status.success() => !String::from_utf8_lossy(&out.stdout).trim().is_empty(),
        _ => true,
    }
}

/// Executes FFmpeg asynchronously with live progress callbacks and instant cancellation support.
pub async fn render_single_clip<F>(
    spec: &ClipRenderSpec<'_>,
    cancel_flag: &Arc<AtomicBool>,
    mut on_progress: F,
) -> StudioResult<PathBuf>
where
    F: FnMut(u8),
{
    let ffmpeg = resolve_binary("ffmpeg").ok_or_else(|| {
        StudioError::Process(
            "FFmpeg not found. Download it in Settings → Dependencies to enable rendering.".into(),
        )
    })?;

    if let Some(parent) = spec.output_video.parent() {
        fs::create_dir_all(parent)?;
    }

    let args = build_render_command_args(spec);
    let mut cmd = Command::new(ffmpeg);
    cmd.args(&args)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    configure_hidden_command(&mut cmd);

    let mut child = cmd.spawn()?;
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| StudioError::Process("Failed to open FFmpeg stdout".into()))?;
    let mut lines = BufReader::new(stdout).lines();

    let total_dur = spec.duration_sec.max(1.0);
    while let Ok(Some(line)) = lines.next_line().await {
        if cancel_flag.load(Ordering::SeqCst) {
            let _ = child.kill().await;
            return Err(StudioError::Cancelled);
        }
        if let Some(secs) = parse_ffmpeg_out_time_secs(&line) {
            let pct = ((secs / total_dur) * 99.0).clamp(1.0, 99.0).round() as u8;
            on_progress(pct);
        }
    }

    let output = child.wait_with_output().await?;
    if cancel_flag.load(Ordering::SeqCst) {
        return Err(StudioError::Cancelled);
    }
    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        return Err(StudioError::Process(format!(
            "FFmpeg render failed: {}",
            stderr.lines().last().unwrap_or("unknown error")
        )));
    }

    on_progress(100);
    Ok(spec.output_video.to_path_buf())
}

/// Merges multiple rendered MP4 clips into 1 compilation video via FFmpeg concat demuxer.
pub async fn merge_clips_compilation(
    clip_paths: &[PathBuf],
    output_path: &Path,
    temp_dir: &Path,
) -> StudioResult<PathBuf> {
    if clip_paths.is_empty() {
        return Err(StudioError::Validation("No clips provided to merge.".into()));
    }
    let ffmpeg = resolve_binary("ffmpeg")
        .ok_or_else(|| StudioError::Process("FFmpeg not found.".into()))?;

    fs::create_dir_all(temp_dir)?;
    if let Some(parent) = output_path.parent() {
        fs::create_dir_all(parent)?;
    }

    let list_file = temp_dir.join(format!("concat_{}.txt", uuid::Uuid::new_v4()));
    let mut content = String::new();
    for p in clip_paths {
        let safe = p.to_string_lossy().replace('\'', "'\\''");
        content.push_str(&format!("file '{safe}'\n"));
    }
    fs::write(&list_file, content)?;

    let mut cmd = Command::new(ffmpeg);
    cmd.args(["-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i"])
        .arg(&list_file)
        .args(["-c", "copy", "-movflags", "+faststart"])
        .arg(output_path);
    configure_hidden_command(&mut cmd);

    let out = cmd.output().await?;
    let _ = fs::remove_file(&list_file);

    if !out.status.success() {
        let err = String::from_utf8_lossy(&out.stderr);
        return Err(StudioError::Process(format!(
            "Merge compilation failed: {}",
            err.lines().last().unwrap_or("unknown")
        )));
    }
    Ok(output_path.to_path_buf())
}

/// Packages rendered clips into a single downloadable `.zip` archive cleanly in pure Rust.
pub fn export_clips_as_zip(clip_paths: &[PathBuf], zip_path: &Path) -> StudioResult<PathBuf> {
    if clip_paths.is_empty() {
        return Err(StudioError::Validation("ZIP clip list is empty.".into()));
    }
    if let Some(parent) = zip_path.parent() {
        fs::create_dir_all(parent)?;
    }

    let file = File::create(zip_path)?;
    let mut zip = ZipWriter::new(file);
    let options = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);

    let mut buf = Vec::new();
    for p in clip_paths {
        if !p.is_file() {
            continue;
        }
        let name = p
            .file_name()
            .map(|n| n.to_string_lossy().into_owned())
            .unwrap_or_else(|| "clip.mp4".into());
        zip.start_file(name, options)
            .map_err(|e| StudioError::Process(format!("ZIP write error: {e}")))?;
        buf.clear();
        File::open(p)?.read_to_end(&mut buf)?;
        zip.write_all(&buf)?;
    }

    zip.finish()
        .map_err(|e| StudioError::Process(format!("ZIP finish error: {e}")))?;
    Ok(zip_path.to_path_buf())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_ffmpeg_progress_microseconds() {
        assert!((parse_ffmpeg_out_time_secs("out_time_us=15500000").unwrap() - 15.5).abs() < 0.001);
        assert!(parse_ffmpeg_out_time_secs("bitrate=2400kbits/s").is_none());
    }

    #[test]
    fn exports_multiple_files_into_valid_zip_archive() {
        let root = std::env::temp_dir().join(format!("larc_zip_test_{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&root).unwrap();
        let f1 = root.join("clip_1.mp4");
        let f2 = root.join("clip_2.mp4");
        fs::write(&f1, b"fake mp4 payload 1").unwrap();
        fs::write(&f2, b"fake mp4 payload 2").unwrap();

        let zip_out = root.join("batch.zip");
        export_clips_as_zip(&[f1, f2], &zip_out).unwrap();
        assert!(zip_out.is_file());

        let reader = File::open(&zip_out).unwrap();
        let mut archive = zip::ZipArchive::new(reader).unwrap();
        assert_eq!(archive.len(), 2);
        assert_eq!(archive.by_index(0).unwrap().name(), "clip_1.mp4");

        let _ = fs::remove_dir_all(&root);
    }
}
