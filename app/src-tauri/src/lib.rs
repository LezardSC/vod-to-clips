pub mod claude;
pub mod claude_status;
pub mod commands;
pub mod lang;
pub mod pipeline;
pub mod proc;
pub mod setup;
pub mod stream;

/// WebKitGTK's DMA-BUF renderer shows a blank window with NVIDIA's driver (and under some
/// Wayland compositors): turn it off unless the user set the variable themselves.
pub fn webkit_env(is_set: impl Fn(&str) -> bool) -> Vec<(&'static str, &'static str)> {
    [("WEBKIT_DISABLE_DMABUF_RENDERER", "1")]
        .into_iter()
        .filter(|(key, _)| !is_set(key))
        .collect()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    #[cfg(target_os = "linux")]
    for (key, value) in webkit_env(|key| std::env::var_os(key).is_some()) {
        // SAFETY: no other thread runs yet; Tauri and WebKit start below.
        unsafe { std::env::set_var(key, value) };
    }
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
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|_, event| {
            if let tauri::RunEvent::Exit = event {
                proc::kill_all();
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn webkit_dmabuf_renderer_is_off_unless_the_user_chose() {
        assert_eq!(
            webkit_env(|_| false),
            [("WEBKIT_DISABLE_DMABUF_RENDERER", "1")]
        );
        assert_eq!(webkit_env(|_| true), []);
    }
}
