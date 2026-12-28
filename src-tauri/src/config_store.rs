use serde::{Deserialize, Serialize};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, OnceLock, RwLock};
use std::time::{SystemTime, UNIX_EPOCH};
use url::Url;

pub const APP_DATA_FOLDER: &str = "LarcClipperPro";
pub const CONFIG_SCHEMA_VERSION: u32 = 2;

type ConfigStamp = Option<(SystemTime, u64)>;

fn config_cache() -> &'static RwLock<Option<(PathBuf, ConfigStamp, AppConfig)>> {
    static CACHE: OnceLock<RwLock<Option<(PathBuf, ConfigStamp, AppConfig)>>> = OnceLock::new();
    CACHE.get_or_init(|| RwLock::new(None))
}

fn file_stamp(path: &Path) -> ConfigStamp {
    let meta = fs::metadata(path).ok()?;
    let modified = meta.modified().ok()?;
    Some((modified, meta.len()))
}

pub fn validate_ai_base_url(raw: &str) -> Result<(), String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Ok(());
    }
    let parsed = Url::parse(trimmed).map_err(|_| "AI Base URL is not a valid URL.".to_string())?;
    if !parsed.username().is_empty() || parsed.password().is_some() {
        return Err("AI Base URL must not embed credentials.".into());
    }
    match parsed.scheme() {
        "https" => Ok(()),
        "http" => {
            let host = parsed.host_str().unwrap_or("").to_ascii_lowercase();
            if matches!(host.as_str(), "localhost" | "127.0.0.1" | "[::1]" | "::1") {
                Ok(())
            } else {
                Err("AI Base URL must use https:// for remote endpoints (http:// is only allowed for localhost).".into())
            }
        }
        _ => Err("AI Base URL must use https:// (or http://localhost for local models).".into()),
    }
}

pub fn validate_sessions_dir_setting(raw: &str) -> Result<(), String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Ok(());
    }
    if trimmed.starts_with(r"\\") || trimmed.starts_with("//") {
        return Err("Network/UNC paths are not allowed for sessions directory.".into());
    }
    let p = Path::new(trimmed);
    if !p.is_absolute() {
        return Err("Sessions directory must be an absolute path.".into());
    }
    if p.parent().is_none() {
        return Err("Drive or filesystem root cannot be used as sessions directory.".into());
    }
    #[cfg(windows)]
    {
        let lower = trimmed.to_ascii_lowercase().replace('/', "\\");
        for blocked in [r":\windows", r":\program files", r":\programdata"] {
            if lower.contains(blocked) {
                return Err("System directories cannot be used as sessions directory.".into());
            }
        }
    }
    Ok(())
}

fn config_io_lock() -> &'static Mutex<()> {
    static LOCK: OnceLock<Mutex<()>> = OnceLock::new();
    LOCK.get_or_init(|| Mutex::new(()))
}

fn brand_kits_io_lock() -> &'static Mutex<()> {
    static LOCK: OnceLock<Mutex<()>> = OnceLock::new();
    LOCK.get_or_init(|| Mutex::new(()))
}

/// Atomically write UTF-8 text via an exclusively created unique sibling `.tmp` file + `sync_all()` + rename.
/// Never falls back to a symlink-following direct write on the target path.
pub fn atomic_write_text(path: &Path, content: &str) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let fname = path
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("file");
    let tmp_path = path.with_file_name(format!(
        ".{fname}.tmp.{}.{}",
        std::process::id(),
        uuid::Uuid::new_v4().simple()
    ));

    let write_res: Result<(), String> = (|| {
        let mut file = fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&tmp_path)
            .map_err(|e| e.to_string())?;
        file.write_all(content.as_bytes()).map_err(|e| e.to_string())?;
        file.sync_all().map_err(|e| e.to_string())?;
        Ok(())
    })();
    if let Err(err) = write_res {
        let _ = fs::remove_file(&tmp_path);
        return Err(err);
    }

    let mut last_err = None;
    for delay_ms in [0u64, 15, 30, 50, 80] {
        if delay_ms > 0 {
            std::thread::sleep(std::time::Duration::from_millis(delay_ms));
        }
        match fs::rename(&tmp_path, path) {
            Ok(()) => return Ok(()),
            Err(err) => last_err = Some(err),
        }
    }
    let _ = fs::remove_file(&tmp_path);
    Err(format!(
        "Atomic replace failed for '{}': {}",
        path.display(),
        last_err.unwrap()
    ))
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

pub fn config_backup_path() -> PathBuf {
    app_data_dir().join("config.backup.json")
}

pub fn brand_kits_file_path() -> PathBuf {
    app_data_dir().join("brand_kits.json")
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct AppConfig {
    pub schema_version: u32,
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

    // YouTube Studio publishing defaults
    pub youtube_default_publish_time: String,
    pub youtube_default_visibility: String,

    // App auto-updater preferences
    pub auto_check_updates: bool,
    pub skipped_update_version: String,
}

impl Default for AppConfig {
    fn default() -> Self {
        Self {
            schema_version: CONFIG_SCHEMA_VERSION,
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
            clip_padding_before: 1.5,
            clip_padding_after: 2.5,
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

            youtube_default_publish_time: "19:00".to_string(),
            youtube_default_visibility: "public".to_string(),

            auto_check_updates: true,
            skipped_update_version: String::new(),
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

fn quarantine_corrupt_config(path: &Path) {
    let ts = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let mut quarantine_path = path.with_file_name(format!("config.corrupt-{ts}.json"));
    if quarantine_path.exists() {
        quarantine_path = path.with_file_name(format!(
            "config.corrupt-{ts}-{}.json",
            &uuid::Uuid::new_v4().simple().to_string()[..8]
        ));
    }
    if fs::rename(path, &quarantine_path).is_err() {
        if fs::copy(path, &quarantine_path).is_ok() {
            let _ = fs::remove_file(path);
        }
    }
}

fn load_config_unlocked() -> AppConfig {
    let path = config_file_path();
    let backup_path = config_backup_path();

    if path.exists() {
        if let Ok(raw) = fs::read_to_string(&path) {
            if let Ok(cfg) = serde_json::from_str::<AppConfig>(&raw) {
                return cfg;
            }
        }
        // Primary config.json is unreadable or corrupt -> quarantine and recover from backup.
        quarantine_corrupt_config(&path);
        if backup_path.is_file() {
            if let Ok(backup_raw) = fs::read_to_string(&backup_path) {
                if let Ok(recovered) = serde_json::from_str::<AppConfig>(&backup_raw) {
                    if let Ok(pretty) = serde_json::to_string_pretty(&recovered) {
                        let _ = atomic_write_text(&path, &pretty);
                    }
                    return recovered;
                }
            }
        }
        return AppConfig::default();
    }

    if backup_path.is_file() {
        if let Ok(backup_raw) = fs::read_to_string(&backup_path) {
            if let Ok(recovered) = serde_json::from_str::<AppConfig>(&backup_raw) {
                if let Ok(pretty) = serde_json::to_string_pretty(&recovered) {
                    let _ = atomic_write_text(&path, &pretty);
                }
                return recovered;
            }
        }
    }

    AppConfig::default()
}

fn save_config_unlocked(cfg: &AppConfig) -> Result<(), String> {
    validate_ai_base_url(&cfg.ai_base_url)?;
    validate_sessions_dir_setting(&cfg.sessions_dir)?;

    let path = config_file_path();
    let backup_path = config_backup_path();
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }

    let mut normalized = cfg.clone();
    if normalized.schema_version == 0 {
        normalized.schema_version = CONFIG_SCHEMA_VERSION;
    }
    let json = serde_json::to_string_pretty(&normalized).map_err(|e| e.to_string())?;
    atomic_write_text(&path, &json)?;
    // Persist one synchronized valid backup after primary commit (avoiding redundant pre-write disk flush).
    atomic_write_text(&backup_path, &json)?;

    if let Ok(mut guard) = config_cache().write() {
        *guard = Some((path.clone(), file_stamp(&path), normalized));
    }
    Ok(())
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct BrandKitRecord {
    pub id: String,
    #[serde(default)]
    pub name: String,
    #[serde(default, alias = "is_default")]
    pub is_default: bool,
    #[serde(default, alias = "payload_json")]
    pub payload_json: String,
}

fn load_brand_kits_unlocked() -> Vec<BrandKitRecord> {
    let path = brand_kits_file_path();
    if let Ok(raw) = fs::read_to_string(&path) {
        if let Ok(list) = serde_json::from_str::<Vec<BrandKitRecord>>(&raw) {
            return list;
        }
    }
    Vec::new()
}

fn save_brand_kits_unlocked(kits: &[BrandKitRecord]) -> Result<(), String> {
    let path = brand_kits_file_path();
    let json = serde_json::to_string_pretty(kits).map_err(|e| e.to_string())?;
    atomic_write_text(&path, &json)
}

pub fn load_brand_kits() -> Vec<BrandKitRecord> {
    let _guard = brand_kits_io_lock().lock().unwrap_or_else(|e| e.into_inner());
    load_brand_kits_unlocked()
}

pub fn save_brand_kit(kit: BrandKitRecord) -> Result<Vec<BrandKitRecord>, String> {
    if kit.id.trim().is_empty() {
        return Err("Brand kit id is required.".into());
    }
    let _guard = brand_kits_io_lock().lock().unwrap_or_else(|e| e.into_inner());
    let mut list = load_brand_kits_unlocked();
    if kit.is_default {
        for item in &mut list {
            if item.id != kit.id {
                item.is_default = false;
            }
        }
    }
    if let Some(existing) = list.iter_mut().find(|item| item.id == kit.id) {
        *existing = kit;
    } else {
        list.push(kit);
    }
    save_brand_kits_unlocked(&list)?;
    Ok(list)
}

pub fn delete_brand_kit(id: &str) -> Result<Vec<BrandKitRecord>, String> {
    let _guard = brand_kits_io_lock().lock().unwrap_or_else(|e| e.into_inner());
    let mut list = load_brand_kits_unlocked();
    list.retain(|item| item.id != id);
    save_brand_kits_unlocked(&list)?;
    Ok(list)
}

pub fn load_config() -> AppConfig {
    let path = config_file_path();
    let stamp = file_stamp(&path);
    if let Ok(guard) = config_cache().read() {
        if let Some((ref cached_path, ref cached_stamp, ref cached_cfg)) = *guard {
            if cached_path == &path && cached_stamp == &stamp && stamp.is_some() {
                return cached_cfg.clone();
            }
        }
    }

    let _guard = config_io_lock().lock().unwrap_or_else(|e| e.into_inner());
    let loaded = load_config_unlocked();
    let fresh_stamp = file_stamp(&path);
    if let Ok(mut guard) = config_cache().write() {
        *guard = Some((path, fresh_stamp, loaded.clone()));
    }
    loaded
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
    pub has_elevenlabs_api_key: bool,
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
        assert!(initial.auto_check_updates);
        assert!(initial.skipped_update_version.is_empty());
        assert_eq!(initial.language, "en");
        assert_eq!(initial.theme, "graphite");
        assert!(initial.ai_model.is_empty());

        let mut updated = initial.clone();
        updated.onboarding_completed = true;
        updated.auto_check_updates = false;
        updated.skipped_update_version = "0.5.1".to_string();
        updated.use_gpu = false;
        updated.clip_padding_before = 1.5;
        save_config(&updated).unwrap();

        let reloaded = load_config();
        assert!(reloaded.onboarding_completed);
        assert!(!reloaded.auto_check_updates);
        assert_eq!(reloaded.skipped_update_version, "0.5.1");
        assert!(!reloaded.use_gpu);
        assert!((reloaded.clip_padding_before - 1.5).abs() < 1e-6);

        // Legacy config JSON lacking updater fields must deserialize with safe defaults
        let legacy: AppConfig = serde_json::from_str(r#"{"schema_version":2}"#).unwrap();
        assert!(legacy.auto_check_updates);
        assert!(legacy.skipped_update_version.is_empty());

        let _ = fs::remove_dir_all(&tmp);
        std::env::remove_var("LARCCLIPPER_DATA_DIR");
    }

    #[test]
    fn legacy_v050_config_with_repliz_and_s3_fields_deserializes_with_youtube_defaults() {
        let _guard = ENV_LOCK.lock().unwrap();
        let tmp = std::env::temp_dir().join(format!("larc_cfg_v050_mig_{}", uuid::Uuid::new_v4()));
        std::env::set_var("LARCCLIPPER_DATA_DIR", &tmp);
        fs::create_dir_all(&tmp).unwrap();

        let legacy_json = r#"{
            "schema_version": 2,
            "onboarding_completed": true,
            "repliz_base_url": "https://api.repliz.com/public",
            "s3_endpoint_url": "https://acct.r2.cloudflarestorage.com",
            "s3_bucket": "old-clips",
            "s3_region": "auto",
            "s3_public_base_url": "https://pub-old.r2.dev",
            "s3_key_prefix": "larcclipper"
        }"#;

        let parsed: AppConfig = serde_json::from_str(legacy_json).unwrap();
        assert!(parsed.onboarding_completed);
        assert_eq!(parsed.youtube_default_publish_time, "19:00");
        assert_eq!(parsed.youtube_default_visibility, "public");

        // Writing legacy JSON to config.json must load cleanly without quarantining
        fs::write(config_file_path(), legacy_json).unwrap();
        let loaded = load_config();
        assert!(loaded.onboarding_completed);
        assert_eq!(loaded.youtube_default_publish_time, "19:00");
        assert_eq!(loaded.youtube_default_visibility, "public");
        let quarantined: Vec<_> = fs::read_dir(&tmp)
            .unwrap()
            .flatten()
            .filter(|e| e.file_name().to_string_lossy().starts_with("config.corrupt-"))
            .collect();
        assert!(quarantined.is_empty());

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

    #[test]
    fn corrupt_config_is_quarantined_and_recovered_from_backup() {
        let _guard = ENV_LOCK.lock().unwrap();
        let tmp = std::env::temp_dir().join(format!("larc_cfg_corrupt_{}", uuid::Uuid::new_v4()));
        std::env::set_var("LARCCLIPPER_DATA_DIR", &tmp);

        let defaults = load_config();
        assert_eq!(defaults.schema_version, 2);
        assert!((defaults.clip_padding_before - 1.5).abs() < 1e-6);
        assert!((defaults.clip_padding_after - 2.5).abs() < 1e-6);

        let mut custom = defaults.clone();
        custom.onboarding_completed = true;
        custom.ai_provider = "openrouter".to_string();
        custom.ai_model = "anthropic/claude-3.5-sonnet".to_string();
        custom.clip_padding_before = 2.0;
        custom.clip_padding_after = 3.5;
        save_config(&custom).unwrap();

        let cfg_path = config_file_path();
        let backup_path = config_backup_path();
        assert!(cfg_path.is_file());
        assert!(backup_path.is_file());

        // Corrupt primary config.json on disk
        let corrupt_payload = "{ broken json ::: truncated";
        fs::write(&cfg_path, corrupt_payload).unwrap();

        // load_config must quarantine corrupt file, recover from backup, and rewrite valid config.json
        let recovered = load_config();
        assert!(recovered.onboarding_completed);
        assert_eq!(recovered.ai_provider, "openrouter");
        assert_eq!(recovered.ai_model, "anthropic/claude-3.5-sonnet");
        assert!((recovered.clip_padding_before - 2.0).abs() < 1e-6);
        assert!((recovered.clip_padding_after - 3.5).abs() < 1e-6);

        let quarantined: Vec<PathBuf> = fs::read_dir(&tmp)
            .unwrap()
            .flatten()
            .map(|e| e.path())
            .filter(|p| {
                p.file_name()
                    .and_then(|n| n.to_str())
                    .map(|n| n.starts_with("config.corrupt-") && n.ends_with(".json"))
                    .unwrap_or(false)
            })
            .collect();
        assert_eq!(quarantined.len(), 1, "Expected 1 quarantined corrupt config file, found {quarantined:?}");
        assert_eq!(fs::read_to_string(&quarantined[0]).unwrap(), corrupt_payload);

        // config.json must now be valid JSON again and not create another quarantine on next load
        let raw_restored = fs::read_to_string(&cfg_path).unwrap();
        let parsed_restored: AppConfig = serde_json::from_str(&raw_restored).unwrap();
        assert_eq!(parsed_restored.ai_model, "anthropic/claude-3.5-sonnet");

        let reloaded = load_config();
        assert_eq!(reloaded.ai_model, "anthropic/claude-3.5-sonnet");
        let quarantined_after: usize = fs::read_dir(&tmp)
            .unwrap()
            .flatten()
            .filter(|e| {
                e.file_name()
                    .to_str()
                    .map(|n| n.starts_with("config.corrupt-") && n.ends_with(".json"))
                    .unwrap_or(false)
            })
            .count();
        assert_eq!(quarantined_after, 1);

        // Corrupt primary without any backup falls back safely to defaults (with schema_version = 2)
        let _ = fs::remove_file(&backup_path);
        fs::write(&cfg_path, "not valid json at all").unwrap();
        let fallback_cfg = load_config();
        assert_eq!(fallback_cfg.schema_version, CONFIG_SCHEMA_VERSION);
        assert!((fallback_cfg.clip_padding_before - 1.5).abs() < 1e-6);
        assert!((fallback_cfg.clip_padding_after - 2.5).abs() < 1e-6);

        let _ = fs::remove_dir_all(&tmp);
        std::env::remove_var("LARCCLIPPER_DATA_DIR");
    }

    #[test]
    fn brand_kits_round_trip_in_appdata() {
        let _guard = ENV_LOCK.lock().unwrap();
        let tmp = std::env::temp_dir().join(format!("larc_bk_test_{}", uuid::Uuid::new_v4()));
        std::env::set_var("LARCCLIPPER_DATA_DIR", &tmp);

        assert!(load_brand_kits().is_empty());

        let kit1 = BrandKitRecord {
            id: "bk_1".to_string(),
            name: "Main Channel".to_string(),
            is_default: true,
            payload_json: r#"{"id":"bk_1","name":"Main Channel","isDefault":true}"#.to_string(),
        };
        let kit2 = BrandKitRecord {
            id: "bk_2".to_string(),
            name: "Podcast Clips".to_string(),
            is_default: false,
            payload_json: r#"{"id":"bk_2","name":"Podcast Clips","isDefault":false}"#.to_string(),
        };

        let after_first = save_brand_kit(kit1.clone()).unwrap();
        assert_eq!(after_first.len(), 1);
        assert!(brand_kits_file_path().is_file());

        let after_second = save_brand_kit(kit2.clone()).unwrap();
        assert_eq!(after_second.len(), 2);

        // Updating kit2 to default must clear is_default on kit1
        let mut kit2_default = kit2.clone();
        kit2_default.is_default = true;
        kit2_default.name = "Podcast Pro".to_string();
        let after_update = save_brand_kit(kit2_default).unwrap();
        assert_eq!(after_update.len(), 2);
        let loaded = load_brand_kits();
        assert_eq!(loaded.iter().find(|k| k.id == "bk_1").unwrap().is_default, false);
        assert_eq!(loaded.iter().find(|k| k.id == "bk_2").unwrap().is_default, true);
        assert_eq!(loaded.iter().find(|k| k.id == "bk_2").unwrap().name, "Podcast Pro");

        // Deleting kit1 removes it cleanly from brand_kits.json
        let after_delete = delete_brand_kit("bk_1").unwrap();
        assert_eq!(after_delete.len(), 1);
        assert_eq!(after_delete[0].id, "bk_2");
        assert_eq!(load_brand_kits().len(), 1);

        let _ = fs::remove_dir_all(&tmp);
        std::env::remove_var("LARCCLIPPER_DATA_DIR");
    }
}
