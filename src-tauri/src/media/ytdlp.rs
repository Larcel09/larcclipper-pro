use std::path::{Path, PathBuf};

use serde_json::Value;
use tokio::process::Command;

use crate::error::{StudioError, StudioResult};
use crate::media::binaries::{configure_hidden_command, resolve_binary};
use crate::models::VideoMetadata;
use crate::subtitles::json3::find_orig_caption_code;

fn apply_common_ytdlp_args(cmd: &mut Command, cookies_path: Option<&Path>) {
    if let Some(c) = cookies_path {
        if c.is_file() {
            cmd.arg("--cookies").arg(c);
        }
    }
    if let Some(ffmpeg) = resolve_binary("ffmpeg") {
        if let Some(parent) = ffmpeg.parent() {
            cmd.arg("--ffmpeg-location").arg(parent);
        }
    }
    if let Some(deno) = resolve_binary("deno") {
        cmd.arg("--js-runtimes")
            .arg(format!("deno:{}", deno.to_string_lossy()));
    }
}

/// Resample YouTube `heatmap` markers (`[{start_time, end_time, value}]`) into 100 normalized 0..=100 buckets.
pub fn resample_heatmap(raw_heatmap: Option<&Vec<Value>>) -> Vec<u8> {
    let Some(items) = raw_heatmap else {
        return Vec::new();
    };
    if items.is_empty() {
        return Vec::new();
    }
    let vals: Vec<f64> = items
        .iter()
        .filter_map(|v| v.get("value").and_then(|x| x.as_f64()))
        .collect();
    if vals.is_empty() {
        return Vec::new();
    }
    let max_val = vals.iter().copied().fold(0.0001_f64, f64::max);
    (0..100)
        .map(|i| {
            let idx = (i * vals.len()) / 100;
            let norm = (vals[idx.min(vals.len() - 1)] / max_val).clamp(0.0, 1.0);
            (norm * 100.0).round() as u8
        })
        .collect()
}

pub fn detect_source_kind(url: &str) -> &'static str {
    let lower = url.to_lowercase();
    if lower.contains("twitch.tv") {
        "twitch"
    } else if lower.contains("drive.google.com") {
        "gdrive"
    } else if lower.starts_with("http://") || lower.starts_with("https://") {
        "youtube"
    } else {
        "local"
    }
}

/// Fetch video metadata, available subtitle tracks, and YouTube Most Replayed heatmap via standalone `yt-dlp`.
pub async fn fetch_video_metadata(
    url: &str,
    cookies_path: Option<&Path>,
) -> StudioResult<VideoMetadata> {
    let source = detect_source_kind(url);
    if source == "local" {
        return probe_local_video(Path::new(url)).await;
    }

    let ytdlp = resolve_binary("yt-dlp")
        .ok_or_else(|| StudioError::Process("yt-dlp not found. Download it in Settings → Dependencies.".into()))?;

    let mut cmd = Command::new(ytdlp);
    cmd.arg("--dump-single-json")
        .arg("--no-warnings")
        .arg("--skip-download")
        .arg("--no-playlist");
    apply_common_ytdlp_args(&mut cmd, cookies_path);
    cmd.arg(url);
    configure_hidden_command(&mut cmd);

    let out = cmd.output().await?;
    if !out.status.success() {
        let err = String::from_utf8_lossy(&out.stderr);
        return Err(StudioError::Process(format!(
            "yt-dlp failed to fetch metadata: {}",
            err.lines().last().unwrap_or("unknown error")
        )));
    }

    let info: Value = serde_json::from_slice(&out.stdout)?;
    let title = info
        .get("title")
        .and_then(|v| v.as_str())
        .unwrap_or("Untitled Video")
        .to_string();
    let channel = info
        .get("channel")
        .or_else(|| info.get("uploader"))
        .and_then(|v| v.as_str())
        .unwrap_or("Unknown Channel")
        .to_string();
    let duration_sec = info.get("duration").and_then(|v| v.as_f64()).unwrap_or(0.0);
    let thumbnail = info
        .get("thumbnail")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();

    let mut subtitle_langs = Vec::new();
    if let Some(subs) = info.get("subtitles").and_then(|v| v.as_object()) {
        for k in subs.keys() {
            subtitle_langs.push(k.clone());
        }
    }
    let orig_caption_code = info
        .get("automatic_captions")
        .and_then(|v| v.as_object())
        .and_then(find_orig_caption_code);
    if let Some(ref orig) = orig_caption_code {
        if !subtitle_langs.contains(orig) {
            subtitle_langs.push(orig.clone());
        }
    }
    let heatmap = resample_heatmap(info.get("heatmap").and_then(|v| v.as_array()));

    Ok(VideoMetadata {
        url: url.to_string(),
        source: source.to_string(),
        title,
        channel,
        duration_sec,
        thumbnail,
        subtitle_langs,
        orig_caption_code,
        heatmap,
    })
}

pub async fn probe_local_video(path: &Path) -> StudioResult<VideoMetadata> {
    if !path.is_file() {
        return Err(StudioError::Validation(format!(
            "Local video file not found: {}",
            path.display()
        )));
    }
    let title = path
        .file_stem()
        .map(|s| s.to_string_lossy().into_owned())
        .unwrap_or_else(|| "Local Video".into());

    let mut duration_sec = 0.0;
    if let Some(ffprobe) = resolve_binary("ffprobe") {
        let mut cmd = Command::new(ffprobe);
        cmd.args([
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
        ])
        .arg(path);
        configure_hidden_command(&mut cmd);
        if let Ok(out) = cmd.output().await {
            if out.status.success() {
                if let Ok(v) = serde_json::from_slice::<Value>(&out.stdout) {
                    duration_sec = v
                        .pointer("/format/duration")
                        .and_then(|d| d.as_str())
                        .and_then(|s| s.parse::<f64>().ok())
                        .unwrap_or(0.0);
                }
            }
        }
    }

    Ok(VideoMetadata {
        url: path.to_string_lossy().into_owned(),
        source: "local".into(),
        title,
        channel: "Local File".into(),
        duration_sec,
        thumbnail: String::new(),
        subtitle_langs: Vec::new(),
        orig_caption_code: None,
        heatmap: Vec::new(),
    })
}

/// Download YouTube SRT + word-level JSON3 subtitles into `out_dir`.
pub async fn download_subtitles(
    url: &str,
    lang_code: &str,
    out_dir: &Path,
    cookies_path: Option<&Path>,
) -> StudioResult<(Option<PathBuf>, Option<PathBuf>)> {
    let ytdlp = resolve_binary("yt-dlp")
        .ok_or_else(|| StudioError::Process("yt-dlp not found. Download it in Settings → Dependencies.".into()))?;
    std::fs::create_dir_all(out_dir)?;

    let out_tpl = out_dir.join("sub.%(ext)s");
    let mut cmd = Command::new(&ytdlp);
    cmd.args([
        "--skip-download",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs",
        lang_code,
        "--sub-format",
        "json3/srt/best",
        "--convert-subs",
        "srt",
        "-o",
    ])
    .arg(&out_tpl);
    apply_common_ytdlp_args(&mut cmd, cookies_path);
    cmd.arg(url);
    configure_hidden_command(&mut cmd);
    let _ = cmd.output().await?;

    // Also fetch raw json3 for word-level timestamps
    let mut cmd_j3 = Command::new(&ytdlp);
    cmd_j3
        .args([
            "--skip-download",
            "--write-auto-subs",
            "--sub-langs",
            lang_code,
            "--sub-format",
            "json3",
            "-o",
        ])
        .arg(&out_tpl);
    apply_common_ytdlp_args(&mut cmd_j3, cookies_path);
    cmd_j3.arg(url);
    configure_hidden_command(&mut cmd_j3);
    let _ = cmd_j3.output().await?;

    let mut srt_path = None;
    let mut json3_path = None;
    for entry in std::fs::read_dir(out_dir)?.flatten() {
        let p = entry.path();
        match p.extension().and_then(|e| e.to_str()) {
            Some("srt") => srt_path = Some(p),
            Some("json3") => json3_path = Some(p),
            _ => {}
        }
    }
    Ok((srt_path, json3_path))
}

/// Download a specific 1080p clip section via `yt-dlp --download-sections`.
pub async fn download_video_section(
    url: &str,
    start_sec: f64,
    end_sec: f64,
    out_file: &Path,
    cookies_path: Option<&Path>,
) -> StudioResult<PathBuf> {
    let ytdlp = resolve_binary("yt-dlp")
        .ok_or_else(|| StudioError::Process("yt-dlp not found. Download it in Settings → Dependencies.".into()))?;
    if let Some(parent) = out_file.parent() {
        std::fs::create_dir_all(parent)?;
    }

    let section = format!("*{:.2}-{:.2}", start_sec.max(0.0), end_sec.max(start_sec + 1.0));
    let mut cmd = Command::new(ytdlp);
    cmd.args([
        "-f",
        "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best",
        "--merge-output-format",
        "mp4",
        "--download-sections",
        &section,
        "--force-keyframes-at-cuts",
        "-o",
    ])
    .arg(out_file);
    apply_common_ytdlp_args(&mut cmd, cookies_path);
    cmd.arg(url);
    configure_hidden_command(&mut cmd);

    let out = cmd.output().await?;
    if !out.status.success() {
        let err = String::from_utf8_lossy(&out.stderr);
        return Err(StudioError::Process(format!(
            "Video segment download failed: {}",
            err.lines().last().unwrap_or("unknown")
        )));
    }
    Ok(out_file.to_path_buf())
}
