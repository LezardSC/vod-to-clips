pub mod claude;
pub mod claude_status;
pub mod commands;
pub mod lang;
pub mod pipeline;
pub mod prefs;
pub mod proc;
pub mod setup;
pub mod stream;

/// WebKitGTK's DMA-BUF renderer shows a blank window with NVIDIA's driver (and under some
/// Wayland compositors): turn it off. Under WSL (`wsl`), WSLg's sound server deadlocks when
/// Windows stops taking its audio, and every video then waits on it until the window freezes:
/// videos play without sound there (`wsl_gpu`, `/dev/dxg`, also keeps Mesa from drawing on the
/// CPU after Zink fails). A variable the user set themselves is left alone.
pub fn webkit_env(
    is_set: impl Fn(&str) -> bool,
    wsl: bool,
    wsl_gpu: bool,
) -> Vec<(&'static str, &'static str)> {
    let mut env = vec![("WEBKIT_DISABLE_DMABUF_RENDERER", "1")];
    if wsl {
        // No real audio sink left: GStreamer's autoaudiosink falls back to a silent one.
        env.push((
            "GST_PLUGIN_FEATURE_RANK",
            "pulsesink:NONE,pipewiresink:NONE,alsasink:NONE,jackaudiosink:NONE,osssink:NONE,oss4sink:NONE",
        ));
    }
    if wsl_gpu {
        env.push(("GALLIUM_DRIVER", "d3d12"));
    }
    env.retain(|(key, _)| !is_set(key));
    env
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    #[cfg(target_os = "linux")]
    for (key, value) in webkit_env(
        |key| std::env::var_os(key).is_some(),
        std::env::var_os("WSL_DISTRO_NAME").is_some(),
        std::path::Path::new("/dev/dxg").exists(),
    ) {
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
            commands::vod_duration,
            commands::send_message,
            commands::confirm_selection,
            commands::resume_job,
            commands::clip_words,
            commands::edit_clip,
            commands::trim_moment,
            commands::undo_clip,
            commands::finish_review,
            commands::cancel_job,
            commands::open_output,
            commands::get_lang,
            commands::set_lang,
            commands::get_prefs,
            commands::set_prefs,
        ])
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|app, event| {
            if let tauri::RunEvent::Exit = event {
                commands::finish_on_exit(app);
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
            webkit_env(|_| false, false, false),
            [("WEBKIT_DISABLE_DMABUF_RENDERER", "1")]
        );
        assert_eq!(webkit_env(|_| true, false, false), []);
    }

    #[test]
    fn wsl_draws_with_its_direct3d_driver_unless_the_user_chose() {
        let env = webkit_env(|_| false, true, true);
        assert!(env.contains(&("GALLIUM_DRIVER", "d3d12")));
        let env = webkit_env(|key| key == "GALLIUM_DRIVER", true, true);
        assert!(!env.iter().any(|(key, _)| *key == "GALLIUM_DRIVER"));
        let env = webkit_env(|_| false, true, false);
        assert!(!env.iter().any(|(key, _)| *key == "GALLIUM_DRIVER"));
    }

    #[test]
    fn wsl_plays_videos_without_sound_unless_the_user_chose() {
        let rank = |env: &[(&str, &'static str)]| {
            env.iter()
                .find(|(key, _)| *key == "GST_PLUGIN_FEATURE_RANK")
                .map(|(_, value)| *value)
        };
        let ranks = rank(&webkit_env(|_| false, true, false)).unwrap();
        for sink in ["pulsesink", "pipewiresink", "alsasink"] {
            assert!(ranks.contains(&format!("{sink}:NONE")), "{sink}");
        }
        assert_eq!(rank(&webkit_env(|_| false, false, false)), None);
        assert_eq!(
            rank(&webkit_env(
                |key| key == "GST_PLUGIN_FEATURE_RANK",
                true,
                false
            )),
            None
        );
    }
}
