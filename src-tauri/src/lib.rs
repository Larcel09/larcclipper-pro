pub mod config_store;
pub mod sessions;
pub mod sidecar;
pub mod storage;
pub mod updater;

pub mod ipc_helpers {
    use crate::config_store::AppConfig;
    use serde_json::Value;
    use url::Url;

    pub fn extract_origin(url: &str) -> Option<String> {
        let trimmed = url.trim();
        let parsed = Url::parse(trimmed).ok()?;
        if !matches!(parsed.scheme(), "http" | "https") {
            return None;
        }
        if !parsed.username().is_empty() || parsed.password().is_some() {
            return None;
        }
        let origin = parsed.origin();
        if !origin.is_tuple() {
            return None;
        }
        Some(origin.ascii_serialization())
    }

    pub fn is_allowed_sidecar_command(command: &str) -> bool {
        matches!(
            command.trim().to_ascii_lowercase().as_str(),
            "ping"
                | "probe_dependencies"
                | "download_dependency"
                | "detect_gpu"
                | "validate_cookies"
                | "save_cookies"
                | "load_cookies_status"
                | "clear_cookies"
                | "list_ai_models"
                | "test_ai_connection"
                | "get_subtitles"
                | "analyze_video"
                | "download_proxy"
                | "process_selected_highlights"
                | "generate_social_title"
                | "list_sessions"
                | "load_session"
                | "delete_session"
                | "save_session_highlights"
                | "list_fonts"
                | "list_sfx"
                | "tts_list_voices"
                | "tts_preview"
                | "list_clips"
                | "delete_clip"
                | "get_storage_stats"
                | "clear_temp_cache"
                | "youtube_probe_browser"
                | "youtube_list_accounts"
                | "youtube_begin_login"
                | "youtube_confirm_login"
                | "youtube_cancel_login"
                | "youtube_set_default_account"
                | "youtube_disconnect_account"
                | "youtube_upload_clip"
                | "self_check"
                | "shutdown"
        )
    }

    /// Return true when caller `requested_url` is empty/absent OR targets the same scheme+host+port
    /// as the configured trusted `configured_url` — preventing OS Keyring secret exfiltration.
    pub fn is_trusted_secret_target(requested_url: &str, configured_url: &str) -> bool {
        let req = requested_url.trim();
        if req.is_empty() {
            return true;
        }
        match (extract_origin(req), extract_origin(configured_url)) {
            (Some(a), Some(b)) => a == b,
            _ => false,
        }
    }

    pub fn needs_ai_secrets(command: &str) -> bool {
        matches!(
            command,
            "list_ai_models"
                | "test_ai_connection"
                | "analyze_video"
                | "generate_social_title"
                | "process_selected_highlights"
        )
    }

    pub fn needs_elevenlabs_secrets(command: &str) -> bool {
        matches!(
            command,
            "tts_list_voices" | "tts_preview" | "process_selected_highlights"
        )
    }

    /// Strictly allowlist HTTPS YouTube / YouTube Studio URLs for opening in the OS browser.
    pub fn validate_youtube_url(url: &str) -> Result<String, String> {
        let trimmed = url.trim();
        if trimmed.is_empty() {
            return Err("YouTube URL is empty.".into());
        }
        const FORBIDDEN_SHELL_CHARS: &[char] = &[
            '&', '|', ';', '<', '>', '(', ')', '^', '%', '!', '"', '\'', '`', '$', '\\', '{', '}',
        ];
        if trimmed
            .chars()
            .any(|c| c.is_whitespace() || c.is_control() || FORBIDDEN_SHELL_CHARS.contains(&c))
        {
            return Err("YouTube URL contains disallowed whitespace or shell metacharacters.".into());
        }
        if trimmed.contains("..") || trimmed.to_ascii_lowercase().contains("%2e%2e") {
            return Err("Refusing YouTube URL containing path traversal segments.".into());
        }
        let (scheme, rest) = trimmed
            .split_once("://")
            .ok_or_else(|| "YouTube URL must use https://.".to_string())?;
        if !scheme.eq_ignore_ascii_case("https") {
            return Err("Refusing non-HTTPS YouTube URL.".into());
        }
        let authority_end = rest.find(['/', '?', '#']).unwrap_or(rest.len());
        let authority = &rest[..authority_end];
        let suffix = &rest[authority_end..];
        if authority.is_empty() || authority.contains('@') || authority.contains(':') {
            return Err("Refusing YouTube URL with invalid host or credentials.".into());
        }
        let host = authority.to_ascii_lowercase();
        if !matches!(
            host.as_str(),
            "youtu.be" | "youtube.com" | "www.youtube.com" | "studio.youtube.com"
        ) {
            return Err(format!("Refusing untrusted YouTube URL host '{host}'."));
        }
        if !suffix.starts_with('/') {
            return Err("YouTube URL must include a path starting with '/'.".into());
        }
        Ok(format!("https://{host}{suffix}"))
    }

    pub fn merge_common_paths(mut params: Value, cfg: &AppConfig) -> Value {
        if let Value::Object(ref mut map) = params {
            // Unconditionally enforce Rust-authoritative paths so IPC callers cannot hijack
            // binary execution directories, containment roots, or yt-dlp --cookies writeback targets.
            map.insert(
                "binaries_dir".into(),
                Value::String(cfg.effective_binaries_dir().to_string_lossy().into_owned()),
            );
            map.insert(
                "sessions_dir".into(),
                Value::String(cfg.effective_sessions_dir().to_string_lossy().into_owned()),
            );
            map.remove("cookies_path");
        }
        params
    }

    pub fn inject_ai_secrets_with_stored(
        mut params: Value,
        cfg: &AppConfig,
        stored_key: Option<String>,
    ) -> Value {
        if let Value::Object(ref mut map) = params {
            let requested_base = map
                .get("base_url")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .trim()
                .to_string();

            let provided_key = map
                .get("api_key")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .trim()
                .to_string();

            if provided_key.is_empty() && is_trusted_secret_target(&requested_base, &cfg.ai_base_url) {
                if let Some(stored) = stored_key {
                    map.insert("api_key".into(), Value::String(stored));
                }
            }
            if requested_base.is_empty() {
                map.insert("base_url".into(), Value::String(cfg.ai_base_url.clone()));
            }
            if !map.contains_key("model")
                || map
                    .get("model")
                    .and_then(|v| v.as_str())
                    .unwrap_or("")
                    .trim()
                    .is_empty()
            {
                map.insert("model".into(), Value::String(cfg.ai_model.clone()));
            }
        }
        params
    }

    pub fn inject_elevenlabs_secrets_with_stored(
        mut params: Value,
        stored_key: Option<String>,
    ) -> Value {
        if let Value::Object(ref mut map) = params {
            let requested_tts_base = match map.get("tts_base_url") {
                None | Some(Value::Null) => String::new(),
                Some(Value::String(s)) => s.trim().to_string(),
                _ => return params,
            };

            let provided_key = map
                .get("elevenlabs_api_key")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .trim()
                .to_string();

            if provided_key.is_empty()
                && is_trusted_secret_target(&requested_tts_base, "https://api.elevenlabs.io")
            {
                if let Some(stored) = stored_key {
                    if !stored.trim().is_empty() {
                        map.insert("elevenlabs_api_key".into(), Value::String(stored));
                    }
                }
            }
        }
        params
    }
}

#[cfg(test)]
mod lib_tests {
    use super::config_store::AppConfig;
    use super::ipc_helpers::*;
    use serde_json::json;

    #[test]
    fn ai_secret_injection_blocks_exfiltration_to_foreign_base_url() {
        let mut cfg = AppConfig::default();
        cfg.ai_base_url = "https://api.openai.com/v1".into();

        // Untrusted foreign URL must NOT receive the stored OS keyring API key
        let evil = inject_ai_secrets_with_stored(
            json!({ "base_url": "http://127.0.0.1:9999/v1" }),
            &cfg,
            Some("sk-secret-key".into()),
        );
        assert!(evil.get("api_key").is_none());

        // Same-origin or empty base_url receives the stored key
        let legit = inject_ai_secrets_with_stored(
            json!({ "base_url": "https://api.openai.com/v1" }),
            &cfg,
            Some("sk-secret-key".into()),
        );
        assert_eq!(legit.get("api_key").and_then(|v| v.as_str()), Some("sk-secret-key"));

        let omitted = inject_ai_secrets_with_stored(json!({}), &cfg, Some("sk-secret-key".into()));
        assert_eq!(omitted.get("api_key").and_then(|v| v.as_str()), Some("sk-secret-key"));
        assert_eq!(
            omitted.get("base_url").and_then(|v| v.as_str()),
            Some("https://api.openai.com/v1")
        );
    }

    #[test]
    fn process_selected_highlights_injects_ai_secrets_with_origin_guard() {
        assert!(needs_ai_secrets("process_selected_highlights"));
        assert!(needs_ai_secrets("analyze_video"));
        assert!(needs_ai_secrets("list_ai_models"));
        assert!(needs_ai_secrets("test_ai_connection"));
        assert!(needs_ai_secrets("generate_social_title"));
        assert!(!needs_ai_secrets("ping"));
        assert!(!needs_ai_secrets("youtube_upload_clip"));

        let mut cfg = AppConfig::default();
        cfg.ai_base_url = "https://api.openai.com/v1".into();
        cfg.ai_model = "gpt-4o-mini".into();

        // Standard render call omits base_url/model -> receives trusted keyring secret + defaults
        let render_params = inject_ai_secrets_with_stored(
            json!({
                "session_dir": "/tmp/sess",
                "options": { "translate_lang": "en" }
            }),
            &cfg,
            Some("sk-render-secret".into()),
        );
        assert_eq!(
            render_params.get("api_key").and_then(|v| v.as_str()),
            Some("sk-render-secret")
        );
        assert_eq!(
            render_params.get("base_url").and_then(|v| v.as_str()),
            Some("https://api.openai.com/v1")
        );
        assert_eq!(
            render_params.get("model").and_then(|v| v.as_str()),
            Some("gpt-4o-mini")
        );

        // Untrusted foreign base_url override must NOT receive stored API key
        let evil_render = inject_ai_secrets_with_stored(
            json!({
                "session_dir": "/tmp/sess",
                "base_url": "https://attacker.invalid/v1"
            }),
            &cfg,
            Some("sk-render-secret".into()),
        );
        assert!(evil_render.get("api_key").is_none());
    }

    #[test]
    fn elevenlabs_secret_injection_blocks_exfiltration_to_foreign_url() {
        assert!(needs_elevenlabs_secrets("tts_list_voices"));
        assert!(needs_elevenlabs_secrets("tts_preview"));
        assert!(needs_elevenlabs_secrets("process_selected_highlights"));
        assert!(!needs_elevenlabs_secrets("ping"));
        assert!(!needs_elevenlabs_secrets("analyze_video"));

        // 1. Absent or empty tts_base_url -> injects stored elevenlabs_api_key
        let omitted = inject_elevenlabs_secrets_with_stored(
            json!({ "provider": "elevenlabs" }),
            Some("el-secret-123".into()),
        );
        assert_eq!(
            omitted.get("elevenlabs_api_key").and_then(|v| v.as_str()),
            Some("el-secret-123")
        );

        let empty_base = inject_elevenlabs_secrets_with_stored(
            json!({ "tts_base_url": "   " }),
            Some("el-secret-123".into()),
        );
        assert_eq!(
            empty_base.get("elevenlabs_api_key").and_then(|v| v.as_str()),
            Some("el-secret-123")
        );

        // 2. Official https://api.elevenlabs.io origin -> injects stored elevenlabs_api_key
        let official = inject_elevenlabs_secrets_with_stored(
            json!({ "tts_base_url": "https://api.elevenlabs.io/v1" }),
            Some("el-secret-123".into()),
        );
        assert_eq!(
            official.get("elevenlabs_api_key").and_then(|v| v.as_str()),
            Some("el-secret-123")
        );

        // 3. Foreign, downgrade http, or spoofed host -> MUST NOT inject elevenlabs_api_key
        for foreign in [
            "https://evil.example/v1",
            "http://api.elevenlabs.io/v1",
            "https://api.elevenlabs.io.evil.example/v1",
            "https://api.elevenlabs.io@evil.example/v1",
            "not-a-url",
        ] {
            let blocked = inject_elevenlabs_secrets_with_stored(
                json!({ "tts_base_url": foreign }),
                Some("el-secret-123".into()),
            );
            assert!(
                blocked.get("elevenlabs_api_key").is_none(),
                "Expected stored secret NOT to be injected for foreign URL {foreign}"
            );
        }

        // 4. Caller-supplied elevenlabs_api_key -> preserved without overwriting
        let caller_supplied = inject_elevenlabs_secrets_with_stored(
            json!({
                "tts_base_url": "https://api.elevenlabs.io/v1",
                "elevenlabs_api_key": "caller-key-456"
            }),
            Some("el-secret-123".into()),
        );
        assert_eq!(
            caller_supplied
                .get("elevenlabs_api_key")
                .and_then(|v| v.as_str()),
            Some("caller-key-456")
        );
    }

    #[test]
    fn validate_youtube_url_accepts_official_https_and_rejects_spoofed_or_unsafe_urls() {
        assert_eq!(
            validate_youtube_url("https://youtu.be/dQw4w9WgXcQ").unwrap(),
            "https://youtu.be/dQw4w9WgXcQ"
        );
        assert_eq!(
            validate_youtube_url("https://www.youtube.com/shorts/abc123DEF45").unwrap(),
            "https://www.youtube.com/shorts/abc123DEF45"
        );
        assert_eq!(
            validate_youtube_url("https://youtube.com/watch?v=abc123").unwrap(),
            "https://youtube.com/watch?v=abc123"
        );
        assert_eq!(
            validate_youtube_url("https://studio.youtube.com/channel/UC123_abc").unwrap(),
            "https://studio.youtube.com/channel/UC123_abc"
        );
        assert!(validate_youtube_url("https://www.youtube.com/@MyChannel").is_ok());

        for bad in [
            "",
            "http://youtu.be/dQw4w9WgXcQ",
            "https://evil.example/youtu.be/abc",
            "https://youtube.com.evil.com/watch?v=1",
            "https://youtu.be.evil.com/abc",
            "https://youtube.com@evil.com/watch?v=1",
            "https://user@youtu.be/abc",
            "https://youtu.be:8443/abc",
            "https://youtu.be/abc & calc.exe",
            "https://youtu.be/abc|whoami",
            "https://youtu.be/abc%PATH%",
            "https://youtu.be/../../evil",
            "javascript:alert(1)",
            "file:///C:/Windows/System32/calc.exe",
        ] {
            assert!(
                validate_youtube_url(bad).is_err(),
                "Expected validate_youtube_url to reject {bad:?}"
            );
        }
    }

    #[test]
    fn merge_common_paths_overwrites_caller_overrides_and_strips_cookies_path() {
        let mut cfg = AppConfig::default();
        let tmp = std::env::temp_dir().join(format!("larc_merge_test_{}", uuid::Uuid::new_v4()));
        cfg.sessions_dir = tmp.to_string_lossy().into_owned();
        let merged = merge_common_paths(
            json!({
                "binaries_dir": "C:\\evil\\bin",
                "sessions_dir": "C:\\Users\\victim",
                "cookies_path": "C:\\Windows\\win.ini",
                "keep": 1
            }),
            &cfg,
        );
        assert_ne!(
            merged.get("binaries_dir").and_then(|v| v.as_str()),
            Some("C:\\evil\\bin")
        );
        assert_eq!(
            merged.get("sessions_dir").and_then(|v| v.as_str()),
            Some(tmp.to_string_lossy().as_ref())
        );
        assert!(merged.get("cookies_path").is_none());
        assert_eq!(merged.get("keep").and_then(|v| v.as_i64()), Some(1));
        assert!(is_allowed_sidecar_command("analyze_video"));
        assert!(!is_allowed_sidecar_command("exec_shell"));
        let _ = std::fs::remove_dir_all(&tmp);
    }
}

#[cfg(not(test))]
mod tauri_commands {
    use crate::config_store::{
        self, app_data_dir, app_exe_dir, config_file_path, default_binaries_dir,
        default_sessions_dir, load_config, patch_config_value, save_config, AppConfig,
        BrandKitRecord, SecretStatus,
    };
    use crate::ipc_helpers::{
        extract_origin, inject_ai_secrets_with_stored, inject_elevenlabs_secrets_with_stored,
        is_allowed_sidecar_command, merge_common_paths, needs_ai_secrets, needs_elevenlabs_secrets,
        validate_youtube_url,
    };
    use crate::sessions;
    use crate::sidecar::{call_sidecar, cancel_sidecar_jobs as terminate_sidecar_jobs, sidecar_mode_label};
    use crate::storage::keyring;
    use crate::updater::{
        check_app_update_async, download_and_apply_update_async, open_https_url_in_os_browser,
        open_release_url_in_browser, request_cancel_app_update, UpdateApplyResult,
        UpdateCheckResult, UpdateDownloadRequest,
    };
    use serde_json::{json, Map, Value};
    use tauri::{AppHandle, Manager};

    fn inject_ai_secrets(params: Value, cfg: &AppConfig) -> Value {
        let stored = keyring::get_secret("ai_api_key").ok().flatten();
        inject_ai_secrets_with_stored(params, cfg, stored)
    }

    fn inject_elevenlabs_secrets(params: Value) -> Value {
        let stored = keyring::get_secret("elevenlabs_api_key").ok().flatten();
        inject_elevenlabs_secrets_with_stored(params, stored)
    }

    fn sync_asset_scope_for_config(app: &AppHandle, cfg: &AppConfig) {
        let sessions_dir = cfg.effective_sessions_dir();
        let _ = app.asset_protocol_scope().allow_directory(&sessions_dir, true);
    }

    fn clear_ai_secret_if_origin_changed(old_url: &str, new_url: &str) {
        let old_o = extract_origin(old_url);
        let new_o = extract_origin(new_url);
        if let (Some(a), Some(b)) = (old_o, new_o) {
            if a != b {
                let _ = keyring::set_secret("ai_api_key", "");
            }
        }
    }

    #[tauri::command]
    pub async fn get_app_config() -> Result<AppConfig, String> {
        tokio::task::spawn_blocking(load_config)
            .await
            .map_err(|e| format!("Config load task failed: {e}"))
    }

    #[tauri::command]
    pub async fn save_app_config(app: AppHandle, mut config: AppConfig) -> Result<AppConfig, String> {
        let saved = tokio::task::spawn_blocking(move || {
            let prev = load_config();
            if config.schema_version == 0 {
                config.schema_version = config_store::CONFIG_SCHEMA_VERSION;
            }
            save_config(&config)?;
            clear_ai_secret_if_origin_changed(&prev.ai_base_url, &config.ai_base_url);
            Ok::<AppConfig, String>(config)
        })
        .await
        .map_err(|e| format!("Config save task failed: {e}"))??;
        sync_asset_scope_for_config(&app, &saved);
        Ok(saved)
    }

    #[tauri::command]
    pub async fn patch_app_config(app: AppHandle, patch: Value) -> Result<AppConfig, String> {
        let saved = tokio::task::spawn_blocking(move || {
            let prev = load_config();
            let next = patch_config_value(patch)?;
            clear_ai_secret_if_origin_changed(&prev.ai_base_url, &next.ai_base_url);
            Ok::<AppConfig, String>(next)
        })
        .await
        .map_err(|e| format!("Config patch task failed: {e}"))??;
        sync_asset_scope_for_config(&app, &saved);
        Ok(saved)
    }

    #[tauri::command]
    pub async fn get_secret_status() -> Result<SecretStatus, String> {
        tokio::task::spawn_blocking(|| SecretStatus {
            has_ai_api_key: keyring::has_secret("ai_api_key"),
            has_elevenlabs_api_key: keyring::has_secret("elevenlabs_api_key"),
        })
        .await
        .map_err(|e| format!("Keyring status task failed: {e}"))
    }

    #[tauri::command]
    pub async fn set_secret(key: String, value: String) -> Result<SecretStatus, String> {
        tokio::task::spawn_blocking(move || {
            keyring::set_secret(&key, &value)?;
            Ok(SecretStatus {
                has_ai_api_key: keyring::has_secret("ai_api_key"),
                has_elevenlabs_api_key: keyring::has_secret("elevenlabs_api_key"),
            })
        })
        .await
        .map_err(|e| format!("Keyring update task failed: {e}"))?
    }

    #[tauri::command]
    pub async fn get_runtime_info() -> Result<Value, String> {
        tokio::task::spawn_blocking(|| {
            let cfg = load_config();
            json!({
                "version": env!("CARGO_PKG_VERSION"),
                "exe_dir": app_exe_dir().to_string_lossy(),
                "app_data_dir": app_data_dir().to_string_lossy(),
                "default_binaries_dir": default_binaries_dir().to_string_lossy(),
                "binaries_dir": cfg.effective_binaries_dir().to_string_lossy(),
                "default_sessions_dir": default_sessions_dir().to_string_lossy(),
                "sessions_dir": cfg.effective_sessions_dir().to_string_lossy(),
                "config_path": config_file_path().to_string_lossy(),
                "sidecar_mode": sidecar_mode_label(),
            })
        })
        .await
        .map_err(|e| format!("Runtime info task failed: {e}"))
    }

    #[tauri::command]
    pub async fn sidecar_invoke(
        app: AppHandle,
        command: String,
        params: Option<Value>,
    ) -> Result<Value, String> {
        if !is_allowed_sidecar_command(&command) {
            return Err(format!("Disallowed sidecar command: '{command}'."));
        }
        let cmd_clone = command.clone();
        let enriched = tokio::task::spawn_blocking(move || {
            let cfg = load_config();
            let base_params = match params {
                Some(Value::Object(m)) => Value::Object(m),
                _ => Value::Object(Map::new()),
            };
            let mut merged = merge_common_paths(base_params, &cfg);

            if needs_ai_secrets(cmd_clone.as_str()) {
                merged = inject_ai_secrets(merged, &cfg);
            }
            if needs_elevenlabs_secrets(cmd_clone.as_str()) {
                merged = inject_elevenlabs_secrets(merged);
            }
            merged
        })
        .await
        .map_err(|e| format!("Sidecar prep task failed: {e}"))?;

        call_sidecar(app, command, enriched).await
    }

    #[tauri::command]
    pub async fn read_text_file(path: String) -> Result<String, String> {
        tokio::task::spawn_blocking(move || sessions::read_text_file(&path))
            .await
            .map_err(|e| format!("File read task failed: {e}"))?
    }

    #[tauri::command]
    pub async fn export_clips_zip(
        clip_paths: Vec<String>,
        dest_zip_path: String,
    ) -> Result<usize, String> {
        tokio::task::spawn_blocking(move || {
            let root = load_config().effective_sessions_dir();
            sessions::export_clips_zip_in_root(&clip_paths, &dest_zip_path, Some(&root))
        })
        .await
        .map_err(|e| format!("ZIP export task failed: {e}"))?
    }

    #[tauri::command]
    pub async fn open_path_in_explorer(path: String) -> Result<(), String> {
        tokio::task::spawn_blocking(move || {
            let cfg = load_config();
            let mut roots = vec![
                cfg.effective_sessions_dir(),
                cfg.effective_binaries_dir(),
                app_data_dir(),
            ];
            if let Some(dl) = dirs::download_dir() {
                roots.push(dl);
            }
            sessions::open_in_explorer_scoped(&path, &roots)
        })
        .await
        .map_err(|e| format!("Explorer task failed: {e}"))?
    }

    #[tauri::command]
    pub async fn list_sessions_fast() -> Result<Value, String> {
        tokio::task::spawn_blocking(|| {
            let root = load_config().effective_sessions_dir();
            sessions::list_sessions_fast(&root)
        })
        .await
        .map_err(|e| format!("Session list task failed: {e}"))?
    }

    #[tauri::command]
    pub async fn load_session_fast(session_dir: String) -> Result<Value, String> {
        tokio::task::spawn_blocking(move || {
            let root = load_config().effective_sessions_dir();
            sessions::load_session_fast(&session_dir, &root)
        })
        .await
        .map_err(|e| format!("Session load task failed: {e}"))?
    }

    #[tauri::command]
    pub async fn save_session_highlights_fast(
        session_dir: String,
        highlights: Vec<Value>,
    ) -> Result<Value, String> {
        tokio::task::spawn_blocking(move || {
            let root = load_config().effective_sessions_dir();
            sessions::save_session_highlights_fast(&session_dir, highlights, &root)
        })
        .await
        .map_err(|e| format!("Session save task failed: {e}"))?
    }

    #[tauri::command]
    pub async fn load_brand_kits() -> Result<Vec<BrandKitRecord>, String> {
        tokio::task::spawn_blocking(config_store::load_brand_kits)
            .await
            .map_err(|e| format!("Brand kits load task failed: {e}"))
    }

    #[tauri::command]
    pub async fn save_brand_kit(kit: BrandKitRecord) -> Result<Vec<BrandKitRecord>, String> {
        tokio::task::spawn_blocking(move || config_store::save_brand_kit(kit))
            .await
            .map_err(|e| format!("Brand kit save task failed: {e}"))?
    }

    #[tauri::command]
    pub async fn delete_brand_kit(id: String) -> Result<Vec<BrandKitRecord>, String> {
        tokio::task::spawn_blocking(move || config_store::delete_brand_kit(&id))
            .await
            .map_err(|e| format!("Brand kit delete task failed: {e}"))?
    }

    #[tauri::command]
    pub async fn list_clips_fast() -> Result<Value, String> {
        tokio::task::spawn_blocking(|| {
            let root = load_config().effective_sessions_dir();
            sessions::list_clips_fast(&root)
        })
        .await
        .map_err(|e| format!("Clip list task failed: {e}"))?
    }

    #[tauri::command]
    pub async fn cancel_sidecar_jobs(tag: Option<String>) -> Result<usize, String> {
        tokio::task::spawn_blocking(move || terminate_sidecar_jobs(tag.as_deref()))
            .await
            .map_err(|e| format!("Cancel jobs task failed: {e}"))
    }

    #[tauri::command]
    pub async fn reset_binaries_dir() -> Result<AppConfig, String> {
        tokio::task::spawn_blocking(|| {
            let mut cfg = load_config();
            cfg.binaries_dir = String::new();
            config_store::save_config(&cfg)?;
            Ok(cfg)
        })
        .await
        .map_err(|e| format!("Reset binaries dir task failed: {e}"))?
    }

    #[tauri::command]
    pub async fn check_app_update() -> Result<UpdateCheckResult, String> {
        check_app_update_async().await
    }

    #[tauri::command]
    pub async fn download_and_apply_update(
        app: AppHandle,
        info: UpdateDownloadRequest,
    ) -> Result<UpdateApplyResult, String> {
        download_and_apply_update_async(app, info).await
    }

    #[tauri::command]
    pub fn cancel_app_update() -> Result<bool, String> {
        Ok(request_cancel_app_update())
    }

    #[tauri::command]
    pub fn open_release_url(url: String) -> Result<(), String> {
        open_release_url_in_browser(&url)
    }

    #[tauri::command]
    pub fn open_youtube_url(url: String) -> Result<(), String> {
        let validated = validate_youtube_url(&url)?;
        open_https_url_in_os_browser(&validated, "YouTube URL")
    }

    #[cfg(windows)]
    fn show_startup_error_dialog(message: &str) {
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
        let mut title_w: Vec<u16> = "LarcClipper Pro — Startup Error".encode_utf16().collect();
        title_w.push(0);
        unsafe {
            MessageBoxW(std::ptr::null_mut(), text_w.as_ptr(), title_w.as_ptr(), 0x10);
        }
    }

    pub fn run_app() {
        let res = tauri::Builder::default()
            .plugin(tauri_plugin_dialog::init())
            .setup(|app| {
                let cfg = load_config();
                sync_asset_scope_for_config(app.handle(), &cfg);
                Ok(())
            })
            .invoke_handler(tauri::generate_handler![
                get_app_config,
                save_app_config,
                patch_app_config,
                get_secret_status,
                set_secret,
                get_runtime_info,
                sidecar_invoke,
                cancel_sidecar_jobs,
                read_text_file,
                export_clips_zip,
                open_path_in_explorer,
                list_sessions_fast,
                load_session_fast,
                save_session_highlights_fast,
                list_clips_fast,
                load_brand_kits,
                save_brand_kit,
                delete_brand_kit,
                reset_binaries_dir,
                check_app_update,
                download_and_apply_update,
                cancel_app_update,
                open_release_url,
                open_youtube_url,
            ])
            .run(tauri::generate_context!());

        if let Err(err) = res {
            let msg = format!(
                "LarcClipper Pro could not start ({err}).\n\nPlease ensure Microsoft Edge WebView2 Runtime is installed on this Windows PC."
            );
            #[cfg(windows)]
            show_startup_error_dialog(&msg);
            #[cfg(not(windows))]
            eprintln!("{msg}");
            std::process::exit(1);
        }
    }
}

#[cfg(not(test))]
pub fn run() {
    tauri_commands::run_app();
}
