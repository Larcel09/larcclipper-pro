pub mod ai;
#[cfg(not(test))]
pub mod commands;
pub mod error;
pub mod media;
pub mod models;
pub mod publish;
pub mod storage;
pub mod subtitles;
pub mod video;

#[cfg(not(test))]
#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    use std::sync::Arc;

    use commands::AppState;
    use storage::db::StudioDb;
    use video::render::ActiveRenderRegistry;

    let db = StudioDb::open_default().expect("Failed to initialize LarcClipper Pro SQLite database");
    if let Ok(Some(saved_bin_dir)) = db.get_setting("binaries_dir") {
        let trimmed = saved_bin_dir.trim();
        if !trimmed.is_empty() {
            media::binaries::set_custom_binaries_dir(Some(std::path::PathBuf::from(trimmed)));
        }
    }
    let state = AppState {
        db: Arc::new(db),
        renders: Arc::new(ActiveRenderRegistry::default()),
    };

    tauri::Builder::default()
        .manage(state)
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![
            commands::probe_engines,
            commands::get_binaries_dir,
            commands::set_binaries_dir,
            commands::reset_binaries_dir,
            commands::download_or_update_dependency,
            commands::download_all_dependencies,
            commands::detect_gpu_encoders,
            commands::detect_gpu_report,
            commands::get_storage_stats,
            commands::clear_temp_cache,
            commands::open_folder_in_explorer,
            commands::read_text_file,
            commands::get_cookies_status,
            commands::save_cookies,
            commands::save_cookies_from_file,
            commands::delete_cookies,
            commands::save_secret_key,
            commands::has_secret_key,
            commands::test_ai_connection,
            commands::fetch_ai_models,
            commands::preview_compiled_prompt,
            commands::generate_social_copy,
            commands::fetch_video_metadata,
            commands::analyze_highlights,
            commands::start_batch_render,
            commands::cancel_render_job,
            commands::export_batch_zip,
            commands::list_repliz_accounts,
            commands::schedule_repliz_post,
            commands::db_list_projects,
            commands::db_save_project,
            commands::db_list_brand_kits,
            commands::db_save_brand_kit,
            commands::db_delete_brand_kit,
            commands::db_get_setting,
            commands::db_set_setting,
        ])
        .run(tauri::generate_context!())
        .expect("Error while running LarcClipper Pro desktop application");
}
