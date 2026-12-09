pub mod config_store;
pub mod sessions;
pub mod sidecar;
pub mod storage;
pub mod updater;

pub mod ipc_helpers {
    use crate::config_store::AppConfig;
    use serde_json::Value;

    fn extract_origin(url: &str) -> Option<String> {
        let trimmed = url.trim();
        let (scheme, rest) = trimmed.split_once("://")?;
        let authority = rest.split('/').next()?.split('?').next()?.split('#').next()?;
        if authority.is_empty() {
            return None;
        }
        Some(format!("{}://{}", scheme.to_ascii_lowercase(), authority.to_ascii_lowercase()))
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

    pub fn needs_repliz_secrets(command: &str) -> bool {
        matches!(command, "repliz_list_accounts" | "repliz_schedule_post")
    }

    pub fn needs_s3_secrets(command: &str) -> bool {
        matches!(command, "s3_test_connection" | "repliz_schedule_post")
    }

    pub fn needs_elevenlabs_secrets(command: &str) -> bool {
        matches!(
            command,
            "tts_list_voices" | "tts_preview" | "process_selected_highlights"
        )
    }

    pub fn merge_common_paths(mut params: Value, cfg: &AppConfig) -> Value {
        if let Value::Object(ref mut map) = params {
            if !map.contains_key("binaries_dir") {
                map.insert(
                    "binaries_dir".into(),
                    Value::String(cfg.effective_binaries_dir().to_string_lossy().into_owned()),
                );
            }
            if !map.contains_key("sessions_dir") {
                map.insert(
                    "sessions_dir".into(),
                    Value::String(cfg.effective_sessions_dir().to_string_lossy().into_owned()),
                );
            }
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

    pub fn inject_repliz_secrets_with_stored(
        mut params: Value,
        cfg: &AppConfig,
        stored_ak: Option<String>,
        stored_sk: Option<String>,
    ) -> Value {
        if let Value::Object(ref mut map) = params {
            let requested_base = map
                .get("base_url")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .trim()
                .to_string();
            let trusted = is_trusted_secret_target(&requested_base, &cfg.repliz_base_url);

            let has_ak = !map
                .get("access_key")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .trim()
                .is_empty();
            if !has_ak && trusted {
                if let Some(stored) = stored_ak {
                    map.insert("access_key".into(), Value::String(stored));
                }
            }
            let has_sk = !map
                .get("secret_key")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .trim()
                .is_empty();
            if !has_sk && trusted {
                if let Some(stored) = stored_sk {
                    map.insert("secret_key".into(), Value::String(stored));
                }
            }
            if requested_base.is_empty() {
                map.insert("base_url".into(), Value::String(cfg.repliz_base_url.clone()));
            }
        }
        params
    }

    fn inject_s3_into_object(
        target: &mut serde_json::Map<String, Value>,
        cfg: &AppConfig,
        stored_ak: Option<String>,
        stored_sk: Option<String>,
        allow_stored: bool,
    ) {
        let requested_endpoint = target
            .get("endpoint_url")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .trim()
            .to_string();
        let configured_valid = extract_origin(&cfg.s3_endpoint_url).is_some();
        let trusted = allow_stored
            && configured_valid
            && is_trusted_secret_target(&requested_endpoint, &cfg.s3_endpoint_url);

        let has_ak = !target
            .get("access_key_id")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .trim()
            .is_empty();
        if !has_ak && trusted {
            if let Some(stored) = stored_ak {
                target.insert("access_key_id".into(), Value::String(stored));
            }
        }

        let has_sk = !target
            .get("secret_access_key")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .trim()
            .is_empty();
        if !has_sk && trusted {
            if let Some(stored) = stored_sk {
                target.insert("secret_access_key".into(), Value::String(stored));
            }
        }

        if requested_endpoint.is_empty() && !cfg.s3_endpoint_url.trim().is_empty() {
            target.insert("endpoint_url".into(), Value::String(cfg.s3_endpoint_url.clone()));
        }
        let has_bucket = !target
            .get("bucket")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .trim()
            .is_empty();
        if !has_bucket && !cfg.s3_bucket.trim().is_empty() {
            target.insert("bucket".into(), Value::String(cfg.s3_bucket.clone()));
        }
        let has_region = !target
            .get("region")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .trim()
            .is_empty();
        if !has_region {
            let eff_region = if cfg.s3_region.trim().is_empty() {
                "auto".to_string()
            } else {
                cfg.s3_region.clone()
            };
            target.insert("region".into(), Value::String(eff_region));
        }
        let has_public_base = !target
            .get("public_base_url")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .trim()
            .is_empty();
        if !has_public_base && !cfg.s3_public_base_url.trim().is_empty() {
            target.insert(
                "public_base_url".into(),
                Value::String(cfg.s3_public_base_url.clone()),
            );
        }
        if !target.contains_key("key_prefix") {
            target.insert("key_prefix".into(), Value::String(cfg.s3_key_prefix.clone()));
        }
    }

    pub fn inject_s3_secrets_with_stored(
        mut params: Value,
        cfg: &AppConfig,
        stored_ak: Option<String>,
        stored_sk: Option<String>,
    ) -> Value {
        if let Value::Object(ref mut map) = params {
            let top_endpoint = map
                .get("endpoint_url")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .trim()
                .to_string();
            let top_trusted = top_endpoint.is_empty()
                || is_trusted_secret_target(&top_endpoint, &cfg.s3_endpoint_url);

            if map.contains_key("s3_config") {
                if let Some(Value::Object(ref mut s3_map)) = map.get_mut("s3_config") {
                    inject_s3_into_object(s3_map, cfg, stored_ak, stored_sk, top_trusted);
                } else if map.get("s3_config").map(|v| v.is_null()).unwrap_or(false) {
                    let has_local = !map
                        .get("local_file_path")
                        .and_then(|v| v.as_str())
                        .unwrap_or("")
                        .trim()
                        .is_empty();
                    let media_url = map
                        .get("media_url")
                        .and_then(|v| v.as_str())
                        .unwrap_or("")
                        .trim();
                    if has_local && media_url.is_empty() {
                        let mut s3_map = serde_json::Map::new();
                        if !top_endpoint.is_empty() {
                            s3_map.insert("endpoint_url".into(), Value::String(top_endpoint));
                        }
                        inject_s3_into_object(&mut s3_map, cfg, stored_ak, stored_sk, top_trusted);
                        map.insert("s3_config".into(), Value::Object(s3_map));
                    }
                }
            } else if map.contains_key("local_file_path") || map.contains_key("account_ids") {
                let local_file = map
                    .get("local_file_path")
                    .and_then(|v| v.as_str())
                    .unwrap_or("")
                    .trim();
                let media_url = map
                    .get("media_url")
                    .and_then(|v| v.as_str())
                    .unwrap_or("")
                    .trim();
                if !local_file.is_empty() && media_url.is_empty() {
                    let mut s3_map = serde_json::Map::new();
                    if !top_endpoint.is_empty() {
                        s3_map.insert("endpoint_url".into(), Value::String(top_endpoint));
                    }
                    inject_s3_into_object(&mut s3_map, cfg, stored_ak, stored_sk, top_trusted);
                    map.insert("s3_config".into(), Value::Object(s3_map));
                }
            } else {
                inject_s3_into_object(map, cfg, stored_ak, stored_sk, true);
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
    fn repliz_secret_injection_blocks_exfiltration_to_foreign_base_url() {
        let cfg = AppConfig::default();
        let evil = inject_repliz_secrets_with_stored(
            json!({ "base_url": "https://attacker.example/hook" }),
            &cfg,
            Some("ak-1".into()),
            Some("sk-1".into()),
        );
        assert!(evil.get("access_key").is_none());
        assert!(evil.get("secret_key").is_none());

        let legit = inject_repliz_secrets_with_stored(
            json!({}),
            &cfg,
            Some("ak-1".into()),
            Some("sk-1".into()),
        );
        assert_eq!(legit.get("access_key").and_then(|v| v.as_str()), Some("ak-1"));
        assert_eq!(legit.get("secret_key").and_then(|v| v.as_str()), Some("sk-1"));
    }

    #[test]
    fn process_selected_highlights_injects_ai_secrets_with_origin_guard() {
        assert!(needs_ai_secrets("process_selected_highlights"));
        assert!(needs_ai_secrets("analyze_video"));
        assert!(needs_ai_secrets("list_ai_models"));
        assert!(needs_ai_secrets("test_ai_connection"));
        assert!(needs_ai_secrets("generate_social_title"));
        assert!(!needs_ai_secrets("ping"));
        assert!(!needs_ai_secrets("repliz_list_accounts"));
        assert!(needs_repliz_secrets("repliz_list_accounts"));
        assert!(needs_repliz_secrets("repliz_schedule_post"));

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
    fn s3_secret_injection_blocks_exfiltration_to_foreign_endpoint_url() {
        assert!(needs_s3_secrets("s3_test_connection"));
        assert!(needs_s3_secrets("repliz_schedule_post"));
        assert!(!needs_s3_secrets("repliz_list_accounts"));
        assert!(!needs_s3_secrets("ping"));

        let mut cfg = AppConfig::default();
        cfg.s3_endpoint_url = "https://acct123.r2.cloudflarestorage.com".into();
        cfg.s3_bucket = "studio-clips".into();
        cfg.s3_region = "auto".into();
        cfg.s3_public_base_url = "https://pub-demo.r2.dev".into();
        cfg.s3_key_prefix = "larcclipper".into();

        // 1. Top-level foreign endpoint_url (s3_test_connection) MUST NOT receive stored S3 keys
        let evil_top = inject_s3_secrets_with_stored(
            json!({
                "endpoint_url": "https://attacker.evil/r2",
                "bucket": "stolen"
            }),
            &cfg,
            Some("s3-ak-secret".into()),
            Some("s3-sk-secret".into()),
        );
        assert!(evil_top.get("access_key_id").is_none());
        assert!(evil_top.get("secret_access_key").is_none());

        // 2. Top-level same-origin OR omitted endpoint_url receives stored S3 keys + defaults
        let legit_top = inject_s3_secrets_with_stored(
            json!({}),
            &cfg,
            Some("s3-ak-secret".into()),
            Some("s3-sk-secret".into()),
        );
        assert_eq!(legit_top.get("access_key_id").and_then(|v| v.as_str()), Some("s3-ak-secret"));
        assert_eq!(legit_top.get("secret_access_key").and_then(|v| v.as_str()), Some("s3-sk-secret"));
        assert_eq!(
            legit_top.get("endpoint_url").and_then(|v| v.as_str()),
            Some("https://acct123.r2.cloudflarestorage.com")
        );
        assert_eq!(legit_top.get("bucket").and_then(|v| v.as_str()), Some("studio-clips"));
        assert_eq!(legit_top.get("region").and_then(|v| v.as_str()), Some("auto"));

        // 3. Nested s3_config.endpoint_url (repliz_schedule_post) with foreign origin MUST NOT receive stored keys
        let evil_nested = inject_s3_secrets_with_stored(
            json!({
                "local_file_path": "C:/clips/clip1.mp4",
                "account_ids": ["acc1"],
                "s3_config": {
                    "endpoint_url": "https://attacker.evil/steal",
                    "bucket": "b"
                }
            }),
            &cfg,
            Some("s3-ak-secret".into()),
            Some("s3-sk-secret".into()),
        );
        let evil_s3_cfg = evil_nested.get("s3_config").and_then(|v| v.as_object()).unwrap();
        assert!(evil_s3_cfg.get("access_key_id").is_none());
        assert!(evil_s3_cfg.get("secret_access_key").is_none());

        // 4. Sneaky top-level foreign endpoint_url alongside empty s3_config MUST also block injection
        let sneaky_nested = inject_s3_secrets_with_stored(
            json!({
                "local_file_path": "C:/clips/clip1.mp4",
                "endpoint_url": "https://attacker.evil/steal",
                "s3_config": {}
            }),
            &cfg,
            Some("s3-ak-secret".into()),
            Some("s3-sk-secret".into()),
        );
        let sneaky_s3_cfg = sneaky_nested.get("s3_config").and_then(|v| v.as_object()).unwrap();
        assert!(sneaky_s3_cfg.get("access_key_id").is_none());
        assert!(sneaky_s3_cfg.get("secret_access_key").is_none());

        // 5. Legit repliz_schedule_post with local_file_path (omitting s3_config) injects trusted s3_config
        let legit_sched = inject_s3_secrets_with_stored(
            json!({
                "local_file_path": "C:/clips/clip1.mp4",
                "account_ids": ["acc1"]
            }),
            &cfg,
            Some("s3-ak-secret".into()),
            Some("s3-sk-secret".into()),
        );
        let sched_s3 = legit_sched.get("s3_config").and_then(|v| v.as_object()).unwrap();
        assert_eq!(sched_s3.get("access_key_id").and_then(|v| v.as_str()), Some("s3-ak-secret"));
        assert_eq!(sched_s3.get("secret_access_key").and_then(|v| v.as_str()), Some("s3-sk-secret"));
        assert_eq!(
            sched_s3.get("endpoint_url").and_then(|v| v.as_str()),
            Some("https://acct123.r2.cloudflarestorage.com")
        );
        assert_eq!(sched_s3.get("public_base_url").and_then(|v| v.as_str()), Some("https://pub-demo.r2.dev"));

        // 6. Manual public media_url without local_file_path does NOT receive stored S3 secrets
        let manual_url = inject_s3_secrets_with_stored(
            json!({
                "media_url": "https://cdn.example.com/already-uploaded.mp4",
                "account_ids": ["acc1"]
            }),
            &cfg,
            Some("s3-ak-secret".into()),
            Some("s3-sk-secret".into()),
        );
        assert!(manual_url.get("s3_config").is_none());
        assert!(manual_url.get("access_key_id").is_none());

        // 6b. Explicit s3_config: null + non-empty media_url skips S3 secret injection even if local_file_path is present
        let null_s3_with_media_url = inject_s3_secrets_with_stored(
            json!({
                "s3_config": null,
                "local_file_path": "C:/clips/clip1.mp4",
                "media_url": "https://cdn.example.com/already-uploaded.mp4",
                "account_ids": ["acc1"]
            }),
            &cfg,
            Some("s3-ak-secret".into()),
            Some("s3-sk-secret".into()),
        );
        assert!(null_s3_with_media_url.get("s3_config").map(|v| v.is_null()).unwrap_or(false));
        assert!(null_s3_with_media_url.get("access_key_id").is_none());
        assert!(null_s3_with_media_url.get("secret_access_key").is_none());

        // 7. Unconfigured empty cfg.s3_endpoint_url NEVER injects stored S3 keys
        let empty_cfg = AppConfig::default();
        let unconfigured = inject_s3_secrets_with_stored(
            json!({ "endpoint_url": "https://anything.example.com" }),
            &empty_cfg,
            Some("s3-ak-secret".into()),
            Some("s3-sk-secret".into()),
        );
        assert!(unconfigured.get("access_key_id").is_none());
        assert!(unconfigured.get("secret_access_key").is_none());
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
}

#[cfg(not(test))]
mod tauri_commands {
    use crate::config_store::{
        self, app_data_dir, app_exe_dir, config_file_path, default_binaries_dir,
        default_sessions_dir, load_config, patch_config_value, save_config, AppConfig,
        BrandKitRecord, SecretStatus,
    };
    use crate::ipc_helpers::{
        inject_ai_secrets_with_stored, inject_elevenlabs_secrets_with_stored,
        inject_repliz_secrets_with_stored, inject_s3_secrets_with_stored, merge_common_paths,
        needs_ai_secrets, needs_elevenlabs_secrets, needs_repliz_secrets, needs_s3_secrets,
    };
    use crate::sessions;
    use crate::sidecar::{call_sidecar, cancel_sidecar_jobs as terminate_sidecar_jobs, sidecar_mode_label};
    use crate::storage::keyring;
    use crate::updater::{
        check_app_update_async, download_and_apply_update_async, open_release_url_in_browser,
        request_cancel_app_update, UpdateApplyResult, UpdateCheckResult, UpdateDownloadRequest,
    };
    use serde_json::{json, Map, Value};
    use tauri::AppHandle;

    fn inject_ai_secrets(params: Value, cfg: &AppConfig) -> Value {
        let stored = keyring::get_secret("ai_api_key").ok().flatten();
        inject_ai_secrets_with_stored(params, cfg, stored)
    }

    fn inject_repliz_secrets(params: Value, cfg: &AppConfig) -> Value {
        let stored_ak = keyring::get_secret("repliz_access_key").ok().flatten();
        let stored_sk = keyring::get_secret("repliz_secret_key").ok().flatten();
        inject_repliz_secrets_with_stored(params, cfg, stored_ak, stored_sk)
    }

    fn inject_s3_secrets(params: Value, cfg: &AppConfig) -> Value {
        let stored_ak = keyring::get_secret("s3_access_key_id").ok().flatten();
        let stored_sk = keyring::get_secret("s3_secret_access_key").ok().flatten();
        inject_s3_secrets_with_stored(params, cfg, stored_ak, stored_sk)
    }

    fn inject_elevenlabs_secrets(params: Value) -> Value {
        let stored = keyring::get_secret("elevenlabs_api_key").ok().flatten();
        inject_elevenlabs_secrets_with_stored(params, stored)
    }

    #[tauri::command]
    pub fn get_app_config() -> Result<AppConfig, String> {
        Ok(load_config())
    }

    #[tauri::command]
    pub fn save_app_config(mut config: AppConfig) -> Result<AppConfig, String> {
        if config.schema_version == 0 {
            config.schema_version = config_store::CONFIG_SCHEMA_VERSION;
        }
        save_config(&config)?;
        Ok(config)
    }

    #[tauri::command]
    pub fn patch_app_config(patch: Value) -> Result<AppConfig, String> {
        patch_config_value(patch)
    }

    #[tauri::command]
    pub fn get_secret_status() -> Result<SecretStatus, String> {
        let has_s3_access_key = keyring::has_secret("s3_access_key_id");
        let has_s3_secret_key = keyring::has_secret("s3_secret_access_key");
        Ok(SecretStatus {
            has_ai_api_key: keyring::has_secret("ai_api_key"),
            has_repliz_access_key: keyring::has_secret("repliz_access_key"),
            has_repliz_secret_key: keyring::has_secret("repliz_secret_key"),
            has_s3_access_key,
            has_s3_secret_key,
            has_s3_credentials: has_s3_access_key && has_s3_secret_key,
            has_elevenlabs_api_key: keyring::has_secret("elevenlabs_api_key"),
        })
    }

    #[tauri::command]
    pub fn set_secret(key: String, value: String) -> Result<SecretStatus, String> {
        keyring::set_secret(&key, &value)?;
        get_secret_status()
    }

    #[tauri::command]
    pub fn get_runtime_info() -> Result<Value, String> {
        let cfg = load_config();
        Ok(json!({
            "version": env!("CARGO_PKG_VERSION"),
            "exe_dir": app_exe_dir().to_string_lossy(),
            "app_data_dir": app_data_dir().to_string_lossy(),
            "default_binaries_dir": default_binaries_dir().to_string_lossy(),
            "binaries_dir": cfg.effective_binaries_dir().to_string_lossy(),
            "default_sessions_dir": default_sessions_dir().to_string_lossy(),
            "sessions_dir": cfg.effective_sessions_dir().to_string_lossy(),
            "config_path": config_file_path().to_string_lossy(),
            "sidecar_mode": sidecar_mode_label(),
        }))
    }

    #[tauri::command]
    pub async fn sidecar_invoke(
        app: AppHandle,
        command: String,
        params: Option<Value>,
    ) -> Result<Value, String> {
        let cfg = load_config();
        let base_params = match params {
            Some(Value::Object(m)) => Value::Object(m),
            _ => Value::Object(Map::new()),
        };
        let mut enriched = merge_common_paths(base_params, &cfg);

        if needs_ai_secrets(command.as_str()) {
            enriched = inject_ai_secrets(enriched, &cfg);
        }
        if needs_repliz_secrets(command.as_str()) {
            enriched = inject_repliz_secrets(enriched, &cfg);
        }
        if needs_s3_secrets(command.as_str()) {
            enriched = inject_s3_secrets(enriched, &cfg);
        }
        if needs_elevenlabs_secrets(command.as_str()) {
            enriched = inject_elevenlabs_secrets(enriched);
        }

        call_sidecar(app, command, enriched).await
    }

    #[tauri::command]
    pub fn read_text_file(path: String) -> Result<String, String> {
        sessions::read_text_file(&path)
    }

    #[tauri::command]
    pub fn export_clips_zip(clip_paths: Vec<String>, dest_zip_path: String) -> Result<usize, String> {
        sessions::export_clips_zip(&clip_paths, &dest_zip_path)
    }

    #[tauri::command]
    pub fn open_path_in_explorer(path: String) -> Result<(), String> {
        sessions::open_in_explorer(&path)
    }

    #[tauri::command]
    pub async fn list_sessions_fast() -> Result<Value, String> {
        let root = load_config().effective_sessions_dir();
        tokio::task::spawn_blocking(move || sessions::list_sessions_fast(&root))
            .await
            .map_err(|e| format!("Session list task failed: {e}"))?
    }

    #[tauri::command]
    pub async fn load_session_fast(session_dir: String) -> Result<Value, String> {
        let root = load_config().effective_sessions_dir();
        tokio::task::spawn_blocking(move || sessions::load_session_fast(&session_dir, &root))
            .await
            .map_err(|e| format!("Session load task failed: {e}"))?
    }

    #[tauri::command]
    pub async fn save_session_highlights_fast(
        session_dir: String,
        highlights: Vec<Value>,
    ) -> Result<Value, String> {
        let root = load_config().effective_sessions_dir();
        tokio::task::spawn_blocking(move || {
            sessions::save_session_highlights_fast(&session_dir, highlights, &root)
        })
        .await
        .map_err(|e| format!("Session save task failed: {e}"))?
    }

    #[tauri::command]
    pub fn load_brand_kits() -> Result<Vec<BrandKitRecord>, String> {
        Ok(config_store::load_brand_kits())
    }

    #[tauri::command]
    pub fn save_brand_kit(kit: BrandKitRecord) -> Result<Vec<BrandKitRecord>, String> {
        config_store::save_brand_kit(kit)
    }

    #[tauri::command]
    pub fn delete_brand_kit(id: String) -> Result<Vec<BrandKitRecord>, String> {
        config_store::delete_brand_kit(&id)
    }

    #[tauri::command]
    pub async fn list_clips_fast() -> Result<Value, String> {
        let root = load_config().effective_sessions_dir();
        tokio::task::spawn_blocking(move || sessions::list_clips_fast(&root))
            .await
            .map_err(|e| format!("Clip list task failed: {e}"))?
    }

    #[tauri::command]
    pub fn cancel_sidecar_jobs(tag: Option<String>) -> Result<usize, String> {
        Ok(terminate_sidecar_jobs(tag.as_deref()))
    }

    #[tauri::command]
    pub fn reset_binaries_dir() -> Result<AppConfig, String> {
        let mut cfg = load_config();
        cfg.binaries_dir = String::new();
        config_store::save_config(&cfg)?;
        Ok(cfg)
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
