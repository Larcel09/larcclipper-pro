use serde::{Deserialize, Serialize};
use std::fs;
use std::path::PathBuf;
use std::sync::{Mutex, OnceLock};

pub const APP_DATA_FOLDER: &str = "LarcClipperPro";

fn config_io_lock() -> &'static Mutex<()> {
    static LOCK: OnceLock<Mutex<()>> = OnceLock::new();
    LOCK.get_or_init(|| Mutex::new(()))
}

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

pub fn app_exe_dir() -> PathBuf {
    if let Ok(launcher_dir) = std::env::var("LARCCLIPPER_LAUNCHER_DIR") {
        let trimmed = launcher_dir.trim();
        if !trimmed.is_empty() {
            return PathBuf::from(trimmed);
        }
    }

    if !cfg!(test) {
        if let Ok(exe) = std::env::current_exe() {
            if let Some(dir) = exe.parent() {
                // During `cargo tauri dev`, anchor to workspace root instead of `src-tauri/target/debug`.
                let dir_str = dir.to_string_lossy().to_lowercase();
                if dir_str.contains("src-tauri\\target\\") || dir_str.contains("src-tauri/target/") {
                    let mut cursor = Some(dir);
                    while let Some(cand) = cursor {
                        if cand.join("larcclipper_core").join("sidecar.py").is_file() {
                            return cand.to_path_buf();
                        }
                        cursor = cand.parent();
                    }
                }
                return dir.to_path_buf();
            }
        }
    }

    app_data_dir()
}

pub fn default_binaries_dir() -> PathBuf {
    if let Ok(explicit) = std::env::var("LARCCLIPPER_BIN_DIR") {
        let trimmed = explicit.trim();
        if !trimmed.is_empty() {
            let dir = PathBuf::from(trimmed);
            let _ = fs::create_dir_all(&dir);
            return dir;
        }
    }

    let candidate = app_exe_dir().join("bin");
    if fs::create_dir_all(&candidate).is_ok() {
        return candidate;
    }

    // Read-only install directory fallback (e.g., C:\Program Files without elevation)
    let fallback = app_data_dir().join("bin");
    let _ = fs::create_dir_all(&fallback);
    fallback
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
            theme: "graphite".to_string(),
            color_mode: "dark".to_string(),

            binaries_dir: String::new(),
            sessions_dir: String::new(),

            ai_provider: "gemini".to_string(),
            ai_base_url: "https://generativelanguage.googleapis.com/v1beta/openai".to_string(),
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
        // Dependencies folder is always fixed next to the application executable.
        default_binaries_dir()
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

fn load_config_unlocked() -> AppConfig {
    let path = config_file_path();
    if let Ok(raw) = fs::read_to_string(&path) {
        if let Ok(cfg) = serde_json::from_str::<AppConfig>(&raw) {
            return cfg;
        }
    }
    AppConfig::default()
}

fn save_config_unlocked(cfg: &AppConfig) -> Result<(), String> {
    let path = config_file_path();
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let json = serde_json::to_string_pretty(cfg).map_err(|e| e.to_string())?;
    let tmp_path = path.with_extension(format!("json.tmp.{}", std::process::id()));
    fs::write(&tmp_path, &json).map_err(|e| e.to_string())?;
    if fs::rename(&tmp_path, &path).is_err() {
        // Fallback if destination is transiently locked on Windows
        let res = fs::write(&path, &json).map_err(|e| e.to_string());
        let _ = fs::remove_file(&tmp_path);
        res?;
    }
    Ok(())
}

pub fn load_config() -> AppConfig {
    let _guard = config_io_lock().lock().unwrap_or_else(|e| e.into_inner());
    load_config_unlocked()
}

pub fn save_config(cfg: &AppConfig) -> Result<(), String> {
    let _guard = config_io_lock().lock().unwrap_or_else(|e| e.into_inner());
    save_config_unlocked(cfg)
}

pub fn patch_config_value(patch: serde_json::Value) -> Result<AppConfig, String> {
    let _guard = config_io_lock().lock().unwrap_or_else(|e| e.into_inner());
    let current = load_config_unlocked();
    let mut merged_val = serde_json::to_value(&current).map_err(|e| e.to_string())?;
    if let (Some(base_obj), Some(patch_obj)) = (merged_val.as_object_mut(), patch.as_object()) {
        for (k, v) in patch_obj {
            base_obj.insert(k.clone(), v.clone());
        }
    }
    let next: AppConfig = serde_json::from_value(merged_val).map_err(|e| e.to_string())?;
    save_config_unlocked(&next)?;
    Ok(next)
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
        assert_eq!(initial.theme, "graphite");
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

    #[test]
    fn patch_config_merges_sequential_and_partial_updates_without_clobbering() {
        let _guard = ENV_LOCK.lock().unwrap();
        let tmp = std::env::temp_dir().join(format!("larc_cfg_patch_{}", uuid::Uuid::new_v4()));
        std::env::set_var("LARCCLIPPER_DATA_DIR", &tmp);

        patch_config_value(serde_json::json!({ "ai_provider": "groq" })).unwrap();
        patch_config_value(serde_json::json!({ "ai_base_url": "https://api.groq.com/openai/v1" })).unwrap();
        let final_cfg = patch_config_value(serde_json::json!({ "ai_model": "llama-3.3-70b" })).unwrap();

        assert_eq!(final_cfg.ai_provider, "groq");
        assert_eq!(final_cfg.ai_base_url, "https://api.groq.com/openai/v1");
        assert_eq!(final_cfg.ai_model, "llama-3.3-70b");

        let _ = fs::remove_dir_all(&tmp);
        std::env::remove_var("LARCCLIPPER_DATA_DIR");
    }

    #[test]
    fn binaries_dir_is_fixed_next_to_launcher_exe_and_ignores_stale_config() {
        let _guard = ENV_LOCK.lock().unwrap();
        let tmp_data = std::env::temp_dir().join(format!("larc_data_fix_{}", uuid::Uuid::new_v4()));
        let tmp_exe = std::env::temp_dir().join(format!("larc_exe_fix_{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&tmp_exe).unwrap();

        std::env::remove_var("LARCCLIPPER_BIN_DIR");
        std::env::set_var("LARCCLIPPER_DATA_DIR", &tmp_data);
        std::env::set_var("LARCCLIPPER_LAUNCHER_DIR", &tmp_exe);

        let mut cfg = AppConfig::default();
        cfg.binaries_dir = "C:\\Users\\old\\AppData\\Local\\LarcClipperPro\\bin".to_string();
        assert_eq!(cfg.effective_binaries_dir(), tmp_exe.join("bin"));
        assert!(tmp_exe.join("bin").is_dir());

        std::env::remove_var("LARCCLIPPER_LAUNCHER_DIR");
        std::env::remove_var("LARCCLIPPER_DATA_DIR");
        let _ = fs::remove_dir_all(&tmp_data);
        let _ = fs::remove_dir_all(&tmp_exe);
    }
}
