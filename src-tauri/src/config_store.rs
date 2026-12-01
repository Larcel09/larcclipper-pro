use serde::{Deserialize, Serialize};
use std::fs;
use std::path::PathBuf;

pub const APP_DATA_FOLDER: &str = "LarcClipperPro";

pub fn app_data_dir() -> PathBuf {
    let dir = if let Ok(custom) = std::env::var("LARCCLIPPER_DATA_DIR") {
        if !custom.trim().is_empty() {
            PathBuf::from(custom.trim())
        } else {
            default_os_data_dir()
        }
    } else {
        default_os_data_dir()
    };
    let _ = fs::create_dir_all(&dir);
    dir
}

fn default_os_data_dir() -> PathBuf {
    dirs::data_local_dir()
        .unwrap_or_else(|| PathBuf::from("."))
        .join(APP_DATA_FOLDER)
}

pub fn default_binaries_dir() -> PathBuf {
    let dir = app_data_dir().join("bin");
    let _ = fs::create_dir_all(&dir);
    dir
}

pub fn default_sessions_dir() -> PathBuf {
    let dir = app_data_dir().join("sessions");
    let _ = fs::create_dir_all(&dir);
    dir
}

pub fn config_file_path() -> PathBuf {
    app_data_dir().join("config.json")
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct AppConfig {
    pub onboarding_completed: bool,
    pub language: String,
    pub theme: String,
    pub color_mode: String,

    // Paths (empty means use AppData defaults)
    pub binaries_dir: String,
    pub sessions_dir: String,

    // AI configuration (model intentionally starts empty -> loaded via Fetch Models)
    pub ai_provider: String,
    pub ai_base_url: String,
    pub ai_model: String,
    pub ai_fallback_models: Vec<String>,
    pub custom_highlight_prompt: String,

    // Video & GPU defaults
    pub use_gpu: bool,
    pub quality_preset: String,
    pub clip_padding_before: f64,
    pub clip_padding_after: f64,
    pub default_aspect_ratio: String,
    pub default_reframe_mode: String,
    pub default_duration_preset: String,
    pub default_num_clips: u32,

    // Captions, Hook & Watermark defaults
    pub captions_enabled: bool,
    pub caption_style: String,
    pub caption_position: String,
    pub caption_words_per_line: u32,
    pub caption_primary_color: String,
    pub caption_highlight_color: String,

    pub hook_enabled: bool,
    pub hook_style: String,
    pub hook_duration: f64,
    pub hook_accent_color: String,

    pub logo_path: String,
    pub logo_position: String,
    pub logo_scale: f64,
    pub logo_opacity: f64,

    pub credit_enabled: bool,
    pub credit_prefix: String,
    pub credit_text: String,
    pub credit_position: String,

    // Repliz direct endpoint (zero third-party proxy)
    pub repliz_base_url: String,
}

impl Default for AppConfig {
    fn default() -> Self {
        Self {
            onboarding_completed: false,
            language: "en".to_string(),
            theme: "midnight".to_string(),
            color_mode: "dark".to_string(),

            binaries_dir: String::new(),
            sessions_dir: String::new(),

            ai_provider: "openai".to_string(),
            ai_base_url: "https://api.openai.com/v1".to_string(),
            ai_model: String::new(),
            ai_fallback_models: Vec::new(),
            custom_highlight_prompt: String::new(),

            use_gpu: true,
            quality_preset: "balanced".to_string(),
            clip_padding_before: 1.0,
            clip_padding_after: 1.0,
            default_aspect_ratio: "9:16".to_string(),
            default_reframe_mode: "face_tracking".to_string(),
            default_duration_preset: "medium".to_string(),
            default_num_clips: 5,

            captions_enabled: true,
            caption_style: "hormozi".to_string(),
            caption_position: "bottom".to_string(),
            caption_words_per_line: 3,
            caption_primary_color: "#FFFFFF".to_string(),
            caption_highlight_color: "#FACC15".to_string(),

            hook_enabled: true,
            hook_style: "viral_box".to_string(),
            hook_duration: 3.5,
            hook_accent_color: "#FACC15".to_string(),

            logo_path: String::new(),
            logo_position: "top-right".to_string(),
            logo_scale: 14.0,
            logo_opacity: 0.85,

            credit_enabled: false,
            credit_prefix: "Source: ".to_string(),
            credit_text: String::new(),
            credit_position: "bottom-right".to_string(),

            repliz_base_url: "https://api.repliz.com/public".to_string(),
        }
    }
}

impl AppConfig {
    pub fn effective_binaries_dir(&self) -> PathBuf {
        if !self.binaries_dir.trim().is_empty() {
            let p = PathBuf::from(self.binaries_dir.trim());
            let _ = fs::create_dir_all(&p);
            p
        } else {
            default_binaries_dir()
        }
    }

    pub fn effective_sessions_dir(&self) -> PathBuf {
        if !self.sessions_dir.trim().is_empty() {
            let p = PathBuf::from(self.sessions_dir.trim());
            let _ = fs::create_dir_all(&p);
            p
        } else {
            default_sessions_dir()
        }
    }
}

pub fn load_config() -> AppConfig {
    let path = config_file_path();
    if let Ok(raw) = fs::read_to_string(&path) {
        if let Ok(cfg) = serde_json::from_str::<AppConfig>(&raw) {
            return cfg;
        }
    }
    AppConfig::default()
}

pub fn save_config(cfg: &AppConfig) -> Result<(), String> {
    let path = config_file_path();
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let json = serde_json::to_string_pretty(cfg).map_err(|e| e.to_string())?;
    fs::write(&path, json).map_err(|e| e.to_string())
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SecretStatus {
    pub has_ai_api_key: bool,
    pub has_repliz_access_key: bool,
    pub has_repliz_secret_key: bool,
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Mutex;

    static ENV_LOCK: Mutex<()> = Mutex::new(());

    #[test]
    fn config_round_trip_in_isolated_dir() {
        let _guard = ENV_LOCK.lock().unwrap();
        let tmp = std::env::temp_dir().join(format!("larc_cfg_test_{}", uuid::Uuid::new_v4()));
        std::env::set_var("LARCCLIPPER_DATA_DIR", &tmp);

        let initial = load_config();
        assert!(!initial.onboarding_completed);
        assert_eq!(initial.language, "en");
        assert!(initial.ai_model.is_empty());

        let mut updated = initial.clone();
        updated.onboarding_completed = true;
        updated.use_gpu = false;
        updated.clip_padding_before = 1.5;
        save_config(&updated).unwrap();

        let reloaded = load_config();
        assert!(reloaded.onboarding_completed);
        assert!(!reloaded.use_gpu);
        assert!((reloaded.clip_padding_before - 1.5).abs() < 1e-6);

        let _ = fs::remove_dir_all(&tmp);
        std::env::remove_var("LARCCLIPPER_DATA_DIR");
    }
}
