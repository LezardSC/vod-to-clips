pub mod claude;
pub mod claude_status;
pub mod commands;
pub mod lang;
pub mod pipeline;
pub mod proc;
pub mod setup;
pub mod stream;

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(commands::AppState::default())
        .invoke_handler(tauri::generate_handler![
            commands::claude_status,
            commands::open_claude_login,
            commands::run_setup,
            commands::start_job,
            commands::send_message,
            commands::confirm_selection,
            commands::resume_job,
            commands::cancel_job,
            commands::open_output,
            commands::get_lang,
            commands::set_lang,
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
