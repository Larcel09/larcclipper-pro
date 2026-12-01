pub mod config_store;
pub mod sessions;
pub mod sidecar;
pub mod storage;

#[cfg(not(test))]
mod tauri_commands {
    use crate::config_store::{
        self, app_data_dir, config_file_path, default_binaries_dir, default_sessions_dir,
        load_config, save_config, AppConfig, SecretStatus,
    };
    use crate::sessions;
    use crate::sidecar::{call_sidecar, sidecar_mode_label};
    use crate::storage::keyring;
    use serde_json::{json, Map, Value};
    use tauri::AppHandle;

    fn merge_common_paths(mut params: Value, cfg: &AppConfig) -> Value {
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

    fn inject_ai_secrets(mut params: Value, cfg: &AppConfig) -> Value {
        if let Value::Object(ref mut map) = params {
            let provided_key = map
                .get("api_key")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .trim()
                .to_string();
            if provided_key.is_empty() {
                if let Ok(Some(stored)) = keyring::get_secret("ai_api_key") {
                    map.insert("api_key".into(), Value::String(stored));
                }
            }
            if !map.contains_key("base_url")
                || map
                    .get("base_url")
                    .and_then(|v| v.as_str())
                    .unwrap_or("")
                    .trim()
                    .is_empty()
            {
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

    fn inject_repliz_secrets(mut params: Value, cfg: &AppConfig) -> Value {
        if let Value::Object(ref mut map) = params {
            let has_ak = !map
                .get("access_key")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .trim()
                .is_empty();
            if !has_ak {
                if let Ok(Some(stored)) = keyring::get_secret("repliz_access_key") {
                    map.insert("access_key".into(), Value::String(stored));
                }
            }
            let has_sk = !map
                .get("secret_key")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .trim()
                .is_empty();
            if !has_sk {
                if let Ok(Some(stored)) = keyring::get_secret("repliz_secret_key") {
                    map.insert("secret_key".into(), Value::String(stored));
                }
            }
            if !map.contains_key("base_url") {
                map.insert("base_url".into(), Value::String(cfg.repliz_base_url.clone()));
            }
        }
        params
    }

    #[tauri::command]
    pub fn get_app_config() -> Result<AppConfig, String> {
        Ok(load_config())
    }

    #[tauri::command]
    pub fn save_app_config(config: AppConfig) -> Result<AppConfig, String> {
        save_config(&config)?;
        Ok(config)
    }

    #[tauri::command]
    pub fn get_secret_status() -> Result<SecretStatus, String> {
        Ok(SecretStatus {
            has_ai_api_key: keyring::has_secret("ai_api_key"),
            has_repliz_access_key: keyring::has_secret("repliz_access_key"),
            has_repliz_secret_key: keyring::has_secret("repliz_secret_key"),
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

        match command.as_str() {
            "list_ai_models"
            | "test_ai_connection"
            | "analyze_video"
            | "generate_social_title" => {
                enriched = inject_ai_secrets(enriched, &cfg);
            }
            "repliz_list_accounts" | "repliz_schedule_post" => {
                enriched = inject_repliz_secrets(enriched, &cfg);
            }
            _ => {}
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
    pub fn reset_binaries_dir() -> Result<AppConfig, String> {
        let mut cfg = load_config();
        cfg.binaries_dir = String::new();
        config_store::save_config(&cfg)?;
        Ok(cfg)
    }

    pub fn run_app() {
        tauri::Builder::default()
            .plugin(tauri_plugin_shell::init())
            .plugin(tauri_plugin_dialog::init())
            .invoke_handler(tauri::generate_handler![
                get_app_config,
                save_app_config,
                get_secret_status,
                set_secret,
                get_runtime_info,
                sidecar_invoke,
                read_text_file,
                export_clips_zip,
                open_path_in_explorer,
                reset_binaries_dir,
            ])
            .run(tauri::generate_context!())
            .expect("error while running LarcClipper Pro");
    }
}

#[cfg(not(test))]
pub fn run() {
    tauri_commands::run_app();
}
