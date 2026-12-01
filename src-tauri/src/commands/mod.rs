use std::fs;
use std::path::PathBuf;
use std::sync::Arc;

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, State};

use crate::ai::client::{
    find_highlights_with_fallback, generate_social_copy as ai_generate_social_copy, list_models,
    test_connection, AiRequestConfig, ConnectionTestResult,
};
use crate::ai::prompts::{build_highlight_prompt, PromptBuildParams};
use crate::media::binaries::{
    configure_hidden_command, default_binaries_dir, managed_binaries_dir, probe_all_binaries,
    resolve_binary, set_custom_binaries_dir,
};
use crate::media::cookies::{delete_cookies as rm_cookies, inspect_cookies_file, save_and_validate_cookies};
use crate::media::downloader::download_or_update_dependency as run_dep_download;
use crate::media::whisper::transcribe_with_whisper_cli;
use crate::media::ytdlp::{
    detect_source_kind, download_subtitles, download_video_section, fetch_video_metadata as ytdlp_fetch_meta,
};
use crate::models::{
    BinaryStatus, BrandKitRecord, CookiesStatus, DependencyProgressEvent, DurationPreset,
    GpuDetectionReport, GpuEncoderInfo, HighlightDto, PipelineProgressEvent, ProjectRecord,
    RenderJobEvent, ReplizAccountDto, ReplizScheduleResult, StorageStats, StylePayload,
    VideoMetadata, WordTiming,
};
use crate::publish::repliz;
use crate::storage::db::StudioDb;
use crate::storage::keyring;
use crate::subtitles::ass::build_ass_subtitle;
use crate::subtitles::json3::parse_json3_words;
use crate::subtitles::srt::{format_transcript_for_ai, parse_srt, parse_srt_timestamp};
use crate::video::gpu::{
    detect_gpu_encoders as probe_gpus, detect_gpu_report as probe_gpu_report, pick_best_encoder,
};
use crate::video::reframe::{aspect_dimensions, ClipRenderSpec};
use crate::video::render::{
    export_clips_as_zip, merge_clips_compilation, probe_has_audio_stream, render_single_clip,
    ActiveRenderRegistry,
};

pub struct AppState {
    pub db: Arc<StudioDb>,
    pub renders: Arc<ActiveRenderRegistry>,
}

fn sanitize_filename(raw: &str, max_len: usize) -> String {
    let cleaned: String = raw
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || c == '-' || c == '_' {
                c
            } else if c.is_whitespace() {
                '_'
            } else {
                '_'
            }
        })
        .collect();
    let trimmed = cleaned.trim_matches('_');
    let shortened: String = trimmed.chars().take(max_len).collect();
    if shortened.is_empty() {
        "clip".into()
    } else {
        shortened
    }
}

fn resolve_api_key(explicit: Option<String>, secret_slot: &str) -> String {
    if let Some(k) = explicit {
        if !k.trim().is_empty() {
            return k;
        }
    }
    keyring::get_secret(secret_slot)
        .ok()
        .flatten()
        .unwrap_or_default()
}

// =========================================================================
// 1. Engine & System Diagnostics
// =========================================================================

#[tauri::command]
pub async fn probe_engines() -> Result<Vec<BinaryStatus>, String> {
    Ok(probe_all_binaries().await)
}

#[tauri::command]
pub fn get_binaries_dir() -> String {
    managed_binaries_dir().to_string_lossy().into_owned()
}

#[tauri::command]
pub fn set_binaries_dir(state: State<'_, AppState>, path: String) -> Result<String, String> {
    let trimmed = path.trim();
    if trimmed.is_empty() {
        return reset_binaries_dir(state);
    }
    let pb = PathBuf::from(trimmed);
    fs::create_dir_all(&pb).map_err(|e| format!("Cannot create dependencies folder: {e}"))?;
    set_custom_binaries_dir(Some(pb.clone()));
    state
        .db
        .set_setting("binaries_dir", trimmed)
        .map_err(|e| e.to_string())?;
    Ok(pb.to_string_lossy().into_owned())
}

#[tauri::command]
pub fn reset_binaries_dir(state: State<'_, AppState>) -> Result<String, String> {
    set_custom_binaries_dir(None);
    state
        .db
        .set_setting("binaries_dir", "")
        .map_err(|e| e.to_string())?;
    Ok(default_binaries_dir().to_string_lossy().into_owned())
}

#[tauri::command]
pub async fn download_or_update_dependency(
    app: AppHandle,
    name: String,
) -> Result<Vec<BinaryStatus>, String> {
    let dep_name = name.clone();
    let res = run_dep_download(&name, |stage, progress, message| {
        let _ = app.emit(
            "dependency:progress",
            DependencyProgressEvent {
                name: dep_name.clone(),
                stage: stage.to_string(),
                progress,
                status: stage.to_string(),
                message: message.to_string(),
            },
        );
    })
    .await;

    if let Err(err) = res {
        let _ = app.emit(
            "dependency:progress",
            DependencyProgressEvent {
                name: name.clone(),
                stage: "error".into(),
                progress: 0,
                status: "error".into(),
                message: err.to_string(),
            },
        );
        return Err(err.to_string());
    }

    Ok(probe_all_binaries().await)
}

#[tauri::command]
pub async fn download_all_dependencies(app: AppHandle) -> Result<Vec<BinaryStatus>, String> {
    let mut failures: Vec<String> = Vec::new();
    for dep in ["yt-dlp", "ffmpeg", "deno", "whisper-cli"] {
        let dep_name = dep.to_string();
        let res = run_dep_download(dep, |stage, progress, message| {
            let _ = app.emit(
                "dependency:progress",
                DependencyProgressEvent {
                    name: dep_name.clone(),
                    stage: stage.to_string(),
                    progress,
                    status: stage.to_string(),
                    message: message.to_string(),
                },
            );
        })
        .await;
        if let Err(err) = res {
            let _ = app.emit(
                "dependency:progress",
                DependencyProgressEvent {
                    name: dep.to_string(),
                    stage: "error".into(),
                    progress: 0,
                    status: "error".into(),
                    message: err.to_string(),
                },
            );
            failures.push(format!("{dep}: {err}"));
        }
    }
    if !failures.is_empty() {
        return Err(format!("Some dependencies failed: {}", failures.join("; ")));
    }
    Ok(probe_all_binaries().await)
}

#[tauri::command]
pub async fn detect_gpu_encoders() -> Result<Vec<GpuEncoderInfo>, String> {
    Ok(probe_gpus().await)
}

#[tauri::command]
pub async fn detect_gpu_report() -> Result<GpuDetectionReport, String> {
    Ok(probe_gpu_report().await)
}

#[tauri::command]
pub fn read_text_file(path: String) -> Result<String, String> {
    fs::read_to_string(&path).map_err(|e| format!("Failed to read file ({path}): {e}"))
}

#[tauri::command]
pub fn get_storage_stats(state: State<'_, AppState>) -> Result<StorageStats, String> {
    state.db.storage_stats().map_err(Into::into)
}

#[tauri::command]
pub fn clear_temp_cache(state: State<'_, AppState>) -> Result<u64, String> {
    state.db.clear_temp_cache().map_err(Into::into)
}

#[tauri::command]
pub fn open_folder_in_explorer(path: String) -> Result<(), String> {
    let target = PathBuf::from(&path);
    let open_target = if target.is_file() {
        target.parent().unwrap_or(&target).to_path_buf()
    } else {
        target
    };
    if !open_target.exists() {
        fs::create_dir_all(&open_target).map_err(|e| e.to_string())?;
    }

    #[cfg(target_os = "windows")]
    {
        std::process::Command::new("explorer")
            .arg(&open_target)
            .spawn()
            .map_err(|e| format!("Failed to open Explorer: {e}"))?;
    }
    #[cfg(target_os = "macos")]
    {
        std::process::Command::new("open")
            .arg(&open_target)
            .spawn()
            .map_err(|e| format!("Failed to open Finder: {e}"))?;
    }
    #[cfg(target_os = "linux")]
    {
        std::process::Command::new("xdg-open")
            .arg(&open_target)
            .spawn()
            .map_err(|e| format!("Failed to open file manager: {e}"))?;
    }
    Ok(())
}

// =========================================================================
// 2. Cookies & OS Keyring
// =========================================================================

#[tauri::command]
pub fn get_cookies_status(state: State<'_, AppState>) -> Result<CookiesStatus, String> {
    Ok(inspect_cookies_file(&state.db.cookies_path()))
}

#[tauri::command]
pub fn save_cookies(state: State<'_, AppState>, content: String) -> Result<CookiesStatus, String> {
    save_and_validate_cookies(&state.db.cookies_path(), &content).map_err(Into::into)
}

#[tauri::command]
pub fn save_cookies_from_file(
    state: State<'_, AppState>,
    file_path: String,
) -> Result<CookiesStatus, String> {
    let raw = fs::read_to_string(&file_path)
        .map_err(|e| format!("Failed to read cookies file ({file_path}): {e}"))?;
    save_and_validate_cookies(&state.db.cookies_path(), &raw).map_err(Into::into)
}

#[tauri::command]
pub fn delete_cookies(state: State<'_, AppState>) -> Result<CookiesStatus, String> {
    rm_cookies(&state.db.cookies_path()).map_err(|e| e.to_string())?;
    Ok(inspect_cookies_file(&state.db.cookies_path()))
}

#[tauri::command]
pub fn save_secret_key(key: String, value: String) -> Result<(), String> {
    keyring::set_secret(&key, &value).map_err(Into::into)
}

#[tauri::command]
pub fn has_secret_key(key: String) -> bool {
    keyring::has_secret(&key)
}

// =========================================================================
// 3. AI Provider & Highlight Pipeline (Locked Cuplik Prompt Engine)
// =========================================================================

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TestAiArgs {
    pub api_key: Option<String>,
    pub base_url: String,
    pub model: String,
}

#[tauri::command]
pub async fn test_ai_connection(args: TestAiArgs) -> Result<ConnectionTestResult, String> {
    let key = resolve_api_key(args.api_key, "ai_api_key");
    test_connection(&key, &args.base_url, &args.model)
        .await
        .map_err(Into::into)
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct FetchModelsArgs {
    pub api_key: Option<String>,
    pub base_url: String,
}

#[tauri::command]
pub async fn fetch_ai_models(args: FetchModelsArgs) -> Result<Vec<String>, String> {
    let key = resolve_api_key(args.api_key, "ai_api_key");
    list_models(&key, &args.base_url).await.map_err(Into::into)
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PreviewPromptArgs {
    pub num_clips: usize,
    pub output_language: String,
    pub video_context: String,
    pub transcript: String,
    pub duration_preset: DurationPreset,
    pub user_direction: Option<String>,
    pub custom_template: Option<String>,
}

#[tauri::command]
pub fn preview_compiled_prompt(args: PreviewPromptArgs) -> String {
    build_highlight_prompt(PromptBuildParams {
        num_clips: args.num_clips,
        output_language: &args.output_language,
        video_context: &args.video_context,
        transcript: &args.transcript,
        duration_preset: args.duration_preset,
        user_direction: args.user_direction.as_deref(),
        custom_template: args.custom_template.as_deref(),
    })
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SocialCopyArgs {
    pub api_key: Option<String>,
    pub base_url: String,
    pub model: String,
    pub title: String,
    pub description: String,
    pub lang: String,
}

#[tauri::command]
pub async fn generate_social_copy(args: SocialCopyArgs) -> Result<String, String> {
    let key = resolve_api_key(args.api_key, "ai_api_key");
    let cfg = AiRequestConfig {
        api_key: key,
        base_url: args.base_url,
        model: args.model,
        fallback_models: Vec::new(),
    };
    ai_generate_social_copy(&cfg, &args.title, &args.description, &args.lang)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn fetch_video_metadata(
    state: State<'_, AppState>,
    url: String,
) -> Result<VideoMetadata, String> {
    let cookies = state.db.cookies_path();
    let opt = if cookies.is_file() {
        Some(cookies.as_path())
    } else {
        None
    };
    ytdlp_fetch_meta(&url, opt).await.map_err(Into::into)
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AnalyzeRequest {
    pub url: String,
    pub api_key: Option<String>,
    pub base_url: String,
    pub model: String,
    pub fallback_models: Vec<String>,
    pub num_clips: usize,
    pub output_language: String,
    pub duration_preset: DurationPreset,
    pub user_direction: Option<String>,
    pub custom_template: Option<String>,
    pub range_start: Option<String>,
    pub range_end: Option<String>,
    pub supplied_srt: Option<String>,
    #[serde(default)]
    pub transcript_source: Option<String>,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AnalyzeResponse {
    pub metadata: VideoMetadata,
    pub highlights: Vec<HighlightDto>,
    pub model_used: String,
}

#[tauri::command]
pub async fn analyze_highlights(
    app: AppHandle,
    state: State<'_, AppState>,
    req: AnalyzeRequest,
) -> Result<AnalyzeResponse, String> {
    let emit_step = |step_index: usize, progress: u8, message: &str| {
        let _ = app.emit(
            "pipeline:progress",
            PipelineProgressEvent {
                step_index,
                progress,
                message: message.to_string(),
            },
        );
    };

    emit_step(0, 12, "Fetching video metadata & YouTube heatmap...");
    let cookies = state.db.cookies_path();
    let cookies_opt = if cookies.is_file() {
        Some(cookies.as_path())
    } else {
        None
    };
    let metadata = ytdlp_fetch_meta(&req.url, cookies_opt)
        .await
        .map_err(|e| e.to_string())?;

    emit_step(1, 35, "Downloading subtitles & word-level timestamps...");
    let work_dir = state
        .db
        .temp_dir
        .join(format!("analyze_{}", uuid::Uuid::new_v4()));
    let mut srt_content = req.supplied_srt.unwrap_or_default();
    let mut word_timings: Vec<WordTiming> = Vec::new();

    let source_kind = detect_source_kind(&req.url);
    let tr_source = req.transcript_source.as_deref().unwrap_or("youtube");

    if srt_content.trim().is_empty() && source_kind != "local" && tr_source != "whisper" {
        let sub_lang = metadata
            .orig_caption_code
            .clone()
            .or_else(|| metadata.subtitle_langs.first().cloned())
            .unwrap_or_else(|| "en,id".to_string());

        let (srt_path, json3_path) = download_subtitles(&req.url, &sub_lang, &work_dir, cookies_opt)
            .await
            .map_err(|e| e.to_string())?;

        if let Some(p) = srt_path {
            srt_content = fs::read_to_string(p).unwrap_or_default();
        }
        if let Some(j3) = json3_path {
            if let Ok(raw_j3) = fs::read_to_string(j3) {
                word_timings = parse_json3_words(&raw_j3).unwrap_or_default();
            }
        }
    }

    if srt_content.trim().is_empty() && (source_kind == "local" || tr_source == "whisper") {
        let models_dir = managed_binaries_dir().join("models");
        let _ = fs::create_dir_all(&models_dir);
        let model_path = fs::read_dir(&models_dir)
            .ok()
            .into_iter()
            .flatten()
            .flatten()
            .map(|e| e.path())
            .find(|p| p.extension().and_then(|e| e.to_str()) == Some("bin"));

        if let Some(model_bin) = model_path {
            if source_kind == "local" {
                let ffmpeg = resolve_binary("ffmpeg").ok_or_else(|| {
                    "FFmpeg is required to extract audio for local Whisper. Download FFmpeg in Settings → Dependencies.".to_string()
                })?;
                let _ = fs::create_dir_all(&work_dir);
                let wav_path = work_dir.join("whisper_input.wav");
                emit_step(1, 30, "Extracting 16kHz audio for local Whisper...");
                let mut ex = tokio::process::Command::new(ffmpeg);
                ex.args(["-y", "-hide_banner", "-loglevel", "error", "-i"])
                    .arg(&req.url)
                    .args(["-vn", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le"])
                    .arg(&wav_path);
                configure_hidden_command(&mut ex);
                let out = ex.output().await.map_err(|e| e.to_string())?;
                if !out.status.success() {
                    let err = String::from_utf8_lossy(&out.stderr);
                    return Err(format!("Failed to extract audio for Whisper: {}", err.lines().last().unwrap_or("unknown")));
                }

                emit_step(1, 45, "Transcribing audio offline with whisper-cli...");
                let out_prefix = work_dir.join("whisper_out");
                let srt_file = transcribe_with_whisper_cli(&wav_path, &model_bin, "auto", &out_prefix)
                    .await
                    .map_err(|e| e.to_string())?;
                srt_content = fs::read_to_string(srt_file).unwrap_or_default();
            }
        } else if source_kind == "local" || tr_source == "whisper" {
            return Err(format!(
                "Local Whisper requires a GGML model file (e.g. ggml-base.bin) inside {} — or switch Transcript Source to SRT and upload an .srt file.",
                models_dir.display()
            ));
        }
    }

    if srt_content.trim().is_empty() {
        return Err(
            "No transcript found for this video. Upload an SRT file or configure local Whisper."
                .into(),
        );
    }

    emit_step(2, 55, "Formatting transcript & applying analysis range...");
    let cues = parse_srt(&srt_content);
    let range_filter = match (req.range_start.as_deref(), req.range_end.as_deref()) {
        (Some(s), Some(e)) => match (parse_srt_timestamp(s), parse_srt_timestamp(e)) {
            (Ok(a), Ok(b)) if b > a => Some((a, b)),
            _ => None,
        },
        _ => None,
    };
    let formatted_transcript = format_transcript_for_ai(&cues, range_filter);
    let video_context = format!("{} — {}", metadata.title, metadata.channel);

    emit_step(3, 75, "Detecting viral highlights via AI (Locked Cuplik Prompt)...");
    let api_key = resolve_api_key(req.api_key, "ai_api_key");
    let cfg = AiRequestConfig {
        api_key,
        base_url: req.base_url,
        model: req.model,
        fallback_models: req.fallback_models,
    };

    let (mut highlights, model_used) = find_highlights_with_fallback(
        &cfg,
        &formatted_transcript,
        &video_context,
        req.num_clips.max(1),
        &req.output_language,
        req.duration_preset,
        req.user_direction.as_deref(),
        req.custom_template.as_deref(),
    )
    .await
    .map_err(|e| e.to_string())?;

    // Attach word list slice for each highlight from json3 when available
    if !word_timings.is_empty() {
        for hl in &mut highlights {
            let slice: Vec<String> = word_timings
                .iter()
                .filter(|w| w.start >= hl.start_sec && w.end <= hl.end_sec)
                .take(40)
                .map(|w| w.word.clone())
                .collect();
            if !slice.is_empty() {
                hl.words = slice;
            }
        }
    }

    let _ = fs::remove_dir_all(&work_dir);
    emit_step(4, 100, "Analysis complete! Highlights ready for curation.");

    Ok(AnalyzeResponse {
        metadata,
        highlights,
        model_used,
    })
}

// =========================================================================
// 4. Native Video Render Queue, Merge Compilation & Batch ZIP Export
// =========================================================================

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct BatchRenderClipInput {
    pub job_id: String,
    pub title: String,
    pub start_sec: f64,
    pub end_sec: f64,
    pub hook_text: String,
    pub speaker_preset: String,
    pub style: StylePayload,
    pub words: Vec<WordTiming>,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct BatchRenderRequest {
    pub source_url_or_path: String,
    pub mode: String, // "separate" | "merge"
    pub encoder: String,
    pub quality: String,
    pub file_prefix: String,
    pub file_suffix: String,
    pub output_folder: String,
    pub clips: Vec<BatchRenderClipInput>,
}

#[tauri::command]
pub async fn start_batch_render(
    app: AppHandle,
    state: State<'_, AppState>,
    req: BatchRenderRequest,
) -> Result<usize, String> {
    if req.clips.is_empty() {
        return Err("Select at least 1 clip to render.".into());
    }

    let accepted = req.clips.len();
    let db = Arc::clone(&state.db);
    let registry = Arc::clone(&state.renders);

    tauri::async_runtime::spawn(async move {
        let detected = probe_gpus().await;
        let chosen_enc = pick_best_encoder(&req.encoder, &detected);
        let out_dir = if req.output_folder.trim().is_empty() {
            db.default_output_dir.clone()
        } else {
            PathBuf::from(&req.output_folder)
        };
        let _ = fs::create_dir_all(&out_dir);
        let cookies = db.cookies_path();
        let cookies_opt = if cookies.is_file() {
            Some(cookies.as_path())
        } else {
            None
        };
        let is_remote = detect_source_kind(&req.source_url_or_path) != "local";
        let mut rendered_files: Vec<PathBuf> = Vec::new();

        for clip in req.clips {
            let cancel_flag = registry.register(&clip.job_id);
            let job_id = clip.job_id.clone();
            let title = clip.title.clone();
            let enc_label = chosen_enc.clone();

            let emit = |stage: &str, progress: u8, status: &str, out_path: Option<String>| {
                let _ = app.emit(
                    "render:progress",
                    RenderJobEvent {
                        job_id: job_id.clone(),
                        title: title.clone(),
                        stage: stage.to_string(),
                        progress,
                        status: status.to_string(),
                        encoder: enc_label.clone(),
                        output_path: out_path,
                    },
                );
            };

            let clip_dur = (clip.end_sec - clip.start_sec).max(1.0);
            let work_dir = db.temp_dir.join(format!("job_{}", sanitize_filename(&clip.job_id, 24)));
            let _ = fs::create_dir_all(&work_dir);

            // Step A: Obtain source video segment
            let (input_path, start_offset) = if is_remote {
                emit("Downloading 1080p video segment...", 10, "rendering", None);
                let seg_out = work_dir.join("segment.mp4");
                match download_video_section(
                    &req.source_url_or_path,
                    clip.start_sec,
                    clip.end_sec,
                    &seg_out,
                    cookies_opt,
                )
                .await
                {
                    Ok(p) => (p, None),
                    Err(e) => {
                        emit(&format!("Segment download failed: {e}"), 0, "failed", None);
                        registry.unregister(&clip.job_id);
                        continue;
                    }
                }
            } else {
                (PathBuf::from(&req.source_url_or_path), Some(clip.start_sec))
            };

            // Step B: Build adaptive ASS caption file if word timings exist
            let (out_w, out_h) = aspect_dimensions(&clip.style.ratio);
            let ass_path = if clip.style.caption_preset != "none" && !clip.words.is_empty() {
                emit("Generating animated ASS captions...", 22, "captions", None);
                let ass_content = build_ass_subtitle(&clip.words, &clip.style, out_w, out_h);
                let p = work_dir.join("captions.ass");
                if fs::write(&p, ass_content).is_ok() {
                    Some(p)
                } else {
                    None
                }
            } else {
                None
            };

            // Step C: Execute FFmpeg Reframe + Burn-in + Audio Mix
            let safe_title = sanitize_filename(&clip.title, 36);
            let final_name = format!("{}{}{}.mp4", req.file_prefix, safe_title, req.file_suffix);
            let output_video = out_dir.join(final_name);

            emit(
                &format!("Rendering video ({})...", chosen_enc.to_uppercase()),
                28,
                "rendering",
                None,
            );

            let has_audio = probe_has_audio_stream(&input_path).await;
            let spec = ClipRenderSpec {
                input_video: &input_path,
                output_video: &output_video,
                start_sec: start_offset,
                duration_sec: clip_dur,
                style: &clip.style,
                speaker_preset: &clip.speaker_preset,
                hook_text: &clip.hook_text,
                ass_subtitle_path: ass_path.as_deref(),
                encoder_id: &chosen_enc,
                quality: &req.quality,
                has_audio,
            };

            let first_attempt = render_single_clip(&spec, &cancel_flag, |pct| {
                let mapped = 28 + ((pct as f64) * 0.71).round() as u8;
                emit(
                    &format!("Render {} ({pct}%)", chosen_enc.to_uppercase()),
                    mapped.min(99),
                    "rendering",
                    None,
                );
            })
            .await;

            // Automatic CPU fallback if hardware GPU encoding fails at runtime
            let final_result = match first_attempt {
                Err(crate::error::StudioError::Process(gpu_err)) if chosen_enc != "cpu" => {
                    emit(
                        &format!(
                            "{} failed ({}) — falling back to CPU (libx264)...",
                            chosen_enc.to_uppercase(),
                            gpu_err.chars().take(60).collect::<String>()
                        ),
                        30,
                        "rendering",
                        None,
                    );
                    let cpu_spec = ClipRenderSpec {
                        encoder_id: "cpu",
                        ..spec
                    };
                    render_single_clip(&cpu_spec, &cancel_flag, |pct| {
                        let mapped = 30 + ((pct as f64) * 0.69).round() as u8;
                        emit(&format!("Render CPU ({pct}%)"), mapped.min(99), "rendering", None);
                    })
                    .await
                }
                other => other,
            };

            match final_result {
                Ok(out_p) => {
                    let out_str = out_p.to_string_lossy().into_owned();
                    rendered_files.push(out_p);
                    emit("Completed · MP4 ready", 100, "done", Some(out_str));
                }
                Err(crate::error::StudioError::Cancelled) => {
                    emit("Cancelled by user", 0, "failed", None);
                }
                Err(e) => {
                    emit(&format!("Error: {e}"), 0, "failed", None);
                }
            }

            let _ = fs::remove_dir_all(&work_dir);
            registry.unregister(&clip.job_id);
        }

        // Optional Merge Compilation step
        if req.mode == "merge" && rendered_files.len() >= 2 {
            let merged_out = out_dir.join(format!(
                "{}Compilation{}.mp4",
                req.file_prefix, req.file_suffix
            ));
            let merge_id = format!("j_merge_{}", uuid::Uuid::new_v4());
            let _ = app.emit(
                "render:progress",
                RenderJobEvent {
                    job_id: merge_id.clone(),
                    title: "Merged Compilation".into(),
                    stage: "Merging selected clips...".into(),
                    progress: 50,
                    status: "rendering".into(),
                    encoder: "copy".into(),
                    output_path: None,
                },
            );
            match merge_clips_compilation(&rendered_files, &merged_out, &db.temp_dir).await {
                Ok(p) => {
                    let _ = app.emit(
                        "render:progress",
                        RenderJobEvent {
                            job_id: merge_id,
                            title: "Merged Compilation".into(),
                            stage: "Compilation MP4 ready".into(),
                            progress: 100,
                            status: "done".into(),
                            encoder: "copy".into(),
                            output_path: Some(p.to_string_lossy().into_owned()),
                        },
                    );
                }
                Err(e) => {
                    let _ = app.emit(
                        "render:progress",
                        RenderJobEvent {
                            job_id: merge_id,
                            title: "Merged Compilation".into(),
                            stage: format!("Merge failed: {e}"),
                            progress: 0,
                            status: "failed".into(),
                            encoder: "copy".into(),
                            output_path: None,
                        },
                    );
                }
            }
        }
    });

    Ok(accepted)
}

#[tauri::command]
pub fn cancel_render_job(state: State<'_, AppState>, job_id: String) -> bool {
    state.renders.cancel(&job_id)
}

#[tauri::command]
pub fn export_batch_zip(clip_paths: Vec<String>, zip_path: String) -> Result<String, String> {
    let inputs: Vec<PathBuf> = clip_paths.into_iter().map(PathBuf::from).collect();
    let out = export_clips_as_zip(&inputs, &PathBuf::from(zip_path)).map_err(|e| e.to_string())?;
    Ok(out.to_string_lossy().into_owned())
}

// =========================================================================
// 5. Repliz Social Media Publisher (Zero ytclip.org!)
// =========================================================================

#[tauri::command]
pub async fn list_repliz_accounts(
    access_key: Option<String>,
    secret_key: Option<String>,
) -> Result<Vec<ReplizAccountDto>, String> {
    let ak = resolve_api_key(access_key, "repliz_access_key");
    let sk = resolve_api_key(secret_key, "repliz_secret_key");
    repliz::list_accounts(&ak, &sk).await.map_err(Into::into)
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ScheduleReplizArgs {
    pub access_key: Option<String>,
    pub secret_key: Option<String>,
    pub account_ids: Vec<String>,
    pub title: String,
    pub description: String,
    pub video_url: String,
    pub schedule_iso: String,
}

#[tauri::command]
pub async fn schedule_repliz_post(
    args: ScheduleReplizArgs,
) -> Result<Vec<ReplizScheduleResult>, String> {
    let ak = resolve_api_key(args.access_key, "repliz_access_key");
    let sk = resolve_api_key(args.secret_key, "repliz_secret_key");
    repliz::schedule_post(
        &ak,
        &sk,
        &args.account_ids,
        &args.title,
        &args.description,
        &args.video_url,
        &args.schedule_iso,
    )
    .await
    .map_err(Into::into)
}

// =========================================================================
// 6. SQLite Local Persistence (Projects, Brand Kits, Settings)
// =========================================================================

#[tauri::command]
pub fn db_list_projects(state: State<'_, AppState>) -> Result<Vec<ProjectRecord>, String> {
    state.db.list_projects().map_err(Into::into)
}

#[tauri::command]
pub fn db_save_project(state: State<'_, AppState>, project: ProjectRecord) -> Result<(), String> {
    state.db.upsert_project(&project).map_err(Into::into)
}

#[tauri::command]
pub fn db_list_brand_kits(state: State<'_, AppState>) -> Result<Vec<BrandKitRecord>, String> {
    state.db.list_brand_kits().map_err(Into::into)
}

#[tauri::command]
pub fn db_save_brand_kit(state: State<'_, AppState>, kit: BrandKitRecord) -> Result<(), String> {
    state.db.upsert_brand_kit(&kit).map_err(Into::into)
}

#[tauri::command]
pub fn db_delete_brand_kit(state: State<'_, AppState>, id: String) -> Result<(), String> {
    state.db.delete_brand_kit(&id).map_err(Into::into)
}

#[tauri::command]
pub fn db_get_setting(state: State<'_, AppState>, key: String) -> Result<Option<String>, String> {
    state.db.get_setting(&key).map_err(Into::into)
}

#[tauri::command]
pub fn db_set_setting(
    state: State<'_, AppState>,
    key: String,
    value: String,
) -> Result<(), String> {
    state.db.set_setting(&key, &value).map_err(Into::into)
}
