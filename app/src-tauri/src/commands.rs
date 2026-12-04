//! Tauri commands and events: the frontend's only way into the Rust side.

use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use serde_json::json;
use tauri::{AppHandle, Emitter, Manager, State};

use crate::claude_status::{self, ClaudeStatus};
use crate::lang::{self, Lang, tr};
use crate::pipeline::{Config, Event, Pipeline, Sink, Start, StartOptions};
use crate::prefs;
use crate::setup::{self, Manifest, Tools};
use crate::tr_fmt;

#[derive(Default)]
pub struct AppState {
    tools: Mutex<Option<Tools>>,
    pipeline: Mutex<Option<Arc<Pipeline>>>,
}

/// The saved language, if the user ever chose one; it also becomes the language of the messages.
#[tauri::command]
pub fn get_lang(app: AppHandle) -> Option<String> {
    let dir = app.path().app_config_dir().ok()?;
    let saved = lang::load(&dir)?;
    lang::set_current(saved);
    Some(saved.code().to_owned())
}

/// Saves the language and applies it to the messages and to the next spawns.
#[tauri::command]
pub fn set_lang(app: AppHandle, state: State<'_, AppState>, lang: String) -> Result<(), String> {
    let chosen = Lang::parse(&lang).ok_or_else(|| format!("unknown language: {lang}"))?;
    lang::set_current(chosen);
    if let Some(p) = state.pipeline.lock().unwrap().as_ref() {
        p.set_lang(chosen);
    }
    let dir = app.path().app_config_dir().map_err(|e| e.to_string())?;
    lang::save(&dir, chosen).map_err(|e| e.to_string())
}

/// The saved preferences (JSON), if the user ever saved some.
#[tauri::command]
pub fn get_prefs(app: AppHandle) -> Option<String> {
    prefs::load(&app.path().app_config_dir().ok()?)
}

/// Saves the preferences; they apply to the VODs whose editing starts from now on.
#[tauri::command]
pub fn set_prefs(app: AppHandle, json: String) -> Result<(), String> {
    let dir = app.path().app_config_dir().map_err(|e| e.to_string())?;
    prefs::save(&dir, &json).map_err(|e| e.to_string())
}

/// Runs `claude --version` and `claude auth status`: seconds of Node start-up, kept off the
/// main thread so the window does not freeze.
#[tauri::command]
pub async fn claude_status() -> ClaudeStatus {
    tauri::async_runtime::spawn_blocking(|| match claude_status::find_claude() {
        Some(bin) => claude_status::check(&bin),
        None => ClaudeStatus::Missing,
    })
    .await
    .unwrap_or(ClaudeStatus::Missing)
}

#[tauri::command]
pub fn open_claude_login() -> Result<(), String> {
    let bin = claude_status::find_claude().ok_or(claude_missing())?;
    claude_status::open_login(&bin).map_err(|e| {
        tr_fmt!(
            "Impossible d'ouvrir la connexion : {e}\nLance « claude auth login » dans un terminal, puis reviens.",
            "Cannot open the sign-in: {e}\nRun \"claude auth login\" in a terminal, then come back."
        )
    })
}

/// Runs the missing first-launch steps, emitting `setup_progress` as it goes.
#[tauri::command]
pub async fn run_setup(app: AppHandle, state: State<'_, AppState>) -> Result<(), String> {
    let path = app.path();
    let data_dir = path.app_local_data_dir().map_err(|e| e.to_string())?;
    let resources = path.resource_dir().map_err(|e| e.to_string())?;
    let emitter = app.clone();
    let tools = tauri::async_runtime::spawn_blocking(move || {
        let gpu = setup::detect_nvidia();
        setup::run(
            &data_dir,
            &resources,
            &Manifest::bundled(),
            gpu,
            |step, fraction| {
                let _ = emitter.emit(
                    "setup_progress",
                    json!({ "step": step, "fraction": fraction }),
                );
            },
        )
    })
    .await
    .map_err(|e| e.to_string())?
    .map_err(|e| e.to_string())?;
    *state.tools.lock().unwrap() = Some(tools);
    Ok(())
}

#[tauri::command]
pub fn start_job(
    app: AppHandle,
    state: State<'_, AppState>,
    vod: String,
    twitch: Option<String>,
    instructions: Option<String>,
    from: Option<f64>,
    to: Option<f64>,
) -> Result<(), String> {
    let twitch = twitch
        .map(|t| t.trim().to_owned())
        .filter(|t| !t.is_empty());
    let instructions = instructions
        .map(|t| t.trim().to_owned())
        .filter(|t| !t.is_empty());
    let opts = StartOptions {
        instructions,
        from,
        to,
    };
    pipeline(&app, &state)?.start_job(vod, twitch, opts)
}

/// The picked VOD's duration in seconds (VOD screen); `None` when it cannot be read.
#[tauri::command]
pub async fn vod_duration(
    app: AppHandle,
    state: State<'_, AppState>,
    vod: String,
) -> Result<Option<f64>, String> {
    let p = pipeline(&app, &state)?;
    blocking(move || Ok(p.vod_duration(vod))).await
}

#[tauri::command]
pub fn send_message(state: State<'_, AppState>, text: String) -> Result<(), String> {
    current(&state)?.send_message(text)
}

/// Sends `keep 1, 3, 5` through the same session.
#[tauri::command]
pub fn confirm_selection(state: State<'_, AppState>, ids: Vec<u32>) -> Result<(), String> {
    current(&state)?.confirm_selection(ids)
}

/// The choice for a VOD with earlier work: `new`, `moments` or `clips`.
#[tauri::command]
pub fn resume_job(state: State<'_, AppState>, start: Start) -> Result<(), String> {
    current(&state)?.resume_job(start)
}

/// The words of clip `id`, for the subtitle editor (`{"cues":[...]}`).
#[tauri::command]
pub async fn clip_words(state: State<'_, AppState>, id: u32) -> Result<String, String> {
    let p = current(&state)?;
    blocking(move || p.clip_words(id)).await
}

/// Applies a manual edit (JSON) to clip `id` and re-renders it: the clip's new card.
#[tauri::command]
pub async fn edit_clip(
    state: State<'_, AppState>,
    id: u32,
    edit: String,
) -> Result<String, String> {
    let p = current(&state)?;
    blocking(move || p.edit_clip(id, edit)).await
}

/// Moves the start and end of proposed moment `id` by these seconds: its new data (validation screen).
#[tauri::command]
pub async fn trim_moment(
    state: State<'_, AppState>,
    id: u32,
    start: f64,
    end: f64,
) -> Result<String, String> {
    let p = current(&state)?;
    blocking(move || p.trim_moment(id, start, end)).await
}

/// Undoes the last change to clip `id`: the clip's card.
#[tauri::command]
pub async fn undo_clip(state: State<'_, AppState>, id: u32) -> Result<String, String> {
    let p = current(&state)?;
    blocking(move || p.undo_clip(id)).await
}

/// "Finished": the versions from before the review go to `previous/`.
#[tauri::command]
pub async fn finish_review(state: State<'_, AppState>) -> Result<(), String> {
    let p = current(&state)?;
    blocking(move || p.finish_review()).await
}

/// The app closes: ends the current review, if nothing else runs.
pub fn finish_on_exit(app: &AppHandle) {
    if let Some(p) = app.try_state::<AppState>().and_then(|s| current(&s).ok()) {
        p.finish_on_exit();
    }
}

/// Runs a pipeline command off the main thread: they wait on `factory`.
async fn blocking<T: Send + 'static>(
    work: impl FnOnce() -> Result<T, String> + Send + 'static,
) -> Result<T, String> {
    tauri::async_runtime::spawn_blocking(work)
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
pub fn cancel_job(state: State<'_, AppState>) {
    if let Ok(p) = current(&state) {
        p.cancel();
    }
}

#[tauri::command]
pub fn open_output(state: State<'_, AppState>) -> Result<(), String> {
    let dir = current(&state)?.output_dir();
    std::fs::create_dir_all(&dir).map_err(|e| {
        tr_fmt!(
            "Dossier des clips inaccessible : {e}",
            "Clips folder unavailable: {e}"
        )
    })?;
    let opener = if cfg!(windows) {
        "explorer"
    } else {
        "xdg-open"
    };
    // explorer.exe exits non-zero even when it opened the folder.
    std::process::Command::new(opener)
        .arg(&dir)
        .spawn()
        .map(|_| ())
        .map_err(|e| {
            tr_fmt!(
                "Impossible d'ouvrir le dossier : {e}",
                "Cannot open the folder: {e}"
            )
        })
}

fn claude_missing() -> &'static str {
    tr(
        "Claude Code n'est pas installé.",
        "Claude Code is not installed.",
    )
}

/// The pipeline, made on first use: it needs the installed tools and Claude Code.
fn pipeline(app: &AppHandle, state: &AppState) -> Result<Arc<Pipeline>, String> {
    let mut slot = state.pipeline.lock().unwrap();
    if let Some(p) = slot.as_ref() {
        return Ok(p.clone());
    }
    let tools = state.tools.lock().unwrap().clone().ok_or(tr(
        "L'installation n'est pas terminée.",
        "The installation is not finished.",
    ))?;
    let claude_bin = claude_status::find_claude().ok_or(claude_missing())?;
    let clips_dir = clips_dir(app)?;
    let emitter = app.clone();
    let sink: Sink = Arc::new(move |event| emit(&emitter, event));
    let config_dir = app.path().app_config_dir().map_err(|e| e.to_string())?;
    let cfg = prefs::with_env(
        Config::for_tools(&tools, claude_bin, clips_dir),
        &config_dir,
    );
    let p = Arc::new(Pipeline::new(cfg, sink));
    *slot = Some(p.clone());
    Ok(p)
}

fn current(state: &AppState) -> Result<Arc<Pipeline>, String> {
    state
        .pipeline
        .lock()
        .unwrap()
        .clone()
        .ok_or_else(|| tr("Aucune VOD en cours.", "No VOD in progress.").to_owned())
}

fn emit(app: &AppHandle, event: Event) {
    let _ = match event {
        Event::Phase { phase, busy } => app.emit("phase", json!({ "phase": phase, "busy": busy })),
        Event::Step(step) => app.emit("step", step),
        Event::Say(text) => app.emit("say", text),
        Event::Progress(line) => app.emit("progress", line),
        Event::Warning(message) => app.emit("warning", message),
        Event::Quota {
            five_hour,
            seven_day,
        } => app.emit(
            "quota",
            json!({ "five_hour": five_hour, "seven_day": seven_day }),
        ),
        Event::Moments(payload) => app.emit("moments", payload),
        Event::Resume { moments, clips } => {
            app.emit("resume", json!({ "moments": moments, "clips": clips }))
        }
        Event::Clips(payload) => app.emit("clips", payload),
        Event::Done { ok, message, files } => app.emit(
            "done",
            json!({ "ok": ok, "message": message, "files": files }),
        ),
    };
}

/// `<Videos>/clips`. Linux systems without XDG user dirs (minimal installs, WSL) have no
/// Videos folder: `~/Videos` then, which the asset scope also allows.
fn clips_dir(app: &AppHandle) -> Result<PathBuf, String> {
    let path = app.path();
    let videos = match path.video_dir() {
        Ok(dir) => dir,
        Err(_) => path.home_dir().map_err(|e| e.to_string())?.join("Videos"),
    };
    Ok(videos.join("clips"))
}
