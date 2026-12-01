use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum DurationPreset {
    Standard,
    Auto,
    #[serde(rename = "15_45")]
    Short15_45,
    #[serde(rename = "30_60")]
    Medium30_60,
    #[serde(rename = "90_180")]
    Long90_180,
}

impl Default for DurationPreset {
    fn default() -> Self {
        Self::Standard
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct VideoMetadata {
    pub url: String,
    pub source: String,
    pub title: String,
    pub channel: String,
    pub duration_sec: f64,
    pub thumbnail: String,
    pub subtitle_langs: Vec<String>,
    pub orig_caption_code: Option<String>,
    pub heatmap: Vec<u8>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RawAiHighlight {
    pub start_time: String,
    pub end_time: String,
    pub title: String,
    #[serde(default)]
    pub description: String,
    #[serde(default)]
    pub reason: Option<String>,
    #[serde(default = "default_score")]
    pub virality_score: u8,
    #[serde(default)]
    pub hook_text: String,
}

fn default_score() -> u8 {
    5
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct HighlightDto {
    pub id: String,
    pub start_sec: f64,
    pub end_sec: f64,
    pub start_time: String,
    pub end_time: String,
    pub ai_start_sec: f64,
    pub ai_end_sec: f64,
    pub title: String,
    pub description: String,
    #[serde(rename = "virality_score")]
    pub virality_score: u8,
    #[serde(rename = "hook_text")]
    pub hook_text: String,
    pub selected: bool,
    pub speaker_preset: String,
    pub words: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct WordTiming {
    pub word: String,
    pub start: f64,
    pub end: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct StylePayload {
    pub ratio: String,
    pub reframe_mode: String,
    pub smoothing: u8,
    pub auto_split_2: bool,
    pub facecam_corner: String,
    pub caption_preset: String,
    pub caption_font: String,
    pub caption_size: u32,
    pub caption_case: String,
    pub one_line_strict: bool,
    pub caption_pos_y: u8,
    pub sync_offset: f64,
    pub auto_emoji: bool,
    pub highlight_keywords: bool,
    pub hook_prefix: String,
    pub hook_suffix: String,
    pub hook_duration: String,
    pub watermark_text: String,
    pub watermark_opacity: u8,
    pub credit_text: String,
    pub bgm_path: Option<String>,
    pub bgm_volume: u8,
    pub bgm_start: f64,
    pub bgm_fade: bool,
    pub sfx_path: Option<String>,
    pub sfx_volume: u8,
    pub voice_boost: u16,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RenderJobEvent {
    pub job_id: String,
    pub title: String,
    pub stage: String,
    pub progress: u8,
    pub status: String,
    pub encoder: String,
    pub output_path: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PipelineProgressEvent {
    pub step_index: usize,
    pub progress: u8,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct BinaryStatus {
    pub name: String,
    pub available: bool,
    pub path: Option<String>,
    pub version: Option<String>,
    pub source: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DependencyProgressEvent {
    pub name: String,
    pub stage: String,
    pub progress: u8,
    pub status: String, // "downloading" | "extracting" | "done" | "error"
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct GpuEncoderInfo {
    pub id: String,
    pub ffmpeg_codec: String,
    pub name: String,
    pub detected: bool,
    pub detail: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct GpuHardwareInfo {
    pub gpu_type: String, // "nvidia" | "amd" | "intel" | "apple" | "none"
    pub name: String,
    pub available: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct GpuDetectionReport {
    pub primary_gpu: GpuHardwareInfo,
    pub all_gpus: Vec<GpuHardwareInfo>,
    pub recommended_encoder_id: String,
    pub recommended_codec: String,
    pub recommended_label: String,
    pub hardware_ready: bool,
    pub ffmpeg_installed: bool,
    pub reason: String,
    pub encoders: Vec<GpuEncoderInfo>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CookiesStatus {
    pub valid: bool,
    pub path: String,
    pub found_keys: Vec<String>,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct StorageStats {
    pub data_dir: String,
    pub temp_dir: String,
    pub output_dir: String,
    pub temp_size_bytes: u64,
    pub temp_size_mb: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct BrandKitRecord {
    pub id: String,
    pub name: String,
    pub is_default: bool,
    pub payload_json: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectRecord {
    pub id: String,
    pub title: String,
    pub channel: String,
    pub source: String,
    pub url: String,
    pub duration: String,
    pub clips_count: u32,
    pub rendered_count: u32,
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ReplizAccountDto {
    pub id: String,
    pub name: String,
    pub handle: String,
    pub platform: String,
    pub connected: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ReplizScheduleResult {
    pub account_id: String,
    pub success: bool,
    pub message: String,
}
