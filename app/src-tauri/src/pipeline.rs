//! Drives one VOD through `factory prepare`, the `/clips --gui` conversation and `factory render`.
//!
//! Rust runs the long mechanical steps itself (no tokens spent waiting); claude decides
//! everything creative. Each step runs on its own thread; only one runs at a time.

use std::collections::BTreeSet;
use std::io::{BufRead, BufReader, Read};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::{Arc, Mutex, MutexGuard};
use std::thread;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::claude::{self, RunConfig};
use crate::lang::{self, Lang, tr};
use crate::proc;
use crate::setup::Tools;
use crate::stream::{Step, UiEvent};
use crate::tr_fmt;

/// Same sentence as the validation page's empty state.
fn no_moments() -> &'static str {
    tr(
        "Aucun moment n'a passé la barre de qualité pour cette VOD.",
        "No moment cleared the quality bar for this VOD.",
    )
}
/// How much of a failed command's stderr reaches claude or the UI.
const ERROR_TAIL: usize = 1500;

#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(tag = "kind", content = "data")]
pub enum Phase {
    Idle,
    Preparing,
    Selecting,
    Validating,
    Editing,
    Rendering,
    /// The VOD has earlier work: the user picks where to resume.
    Choosing,
    /// The finished clips are on screen for corrections.
    Reviewing,
    Done,
    Failed(Failure),
}

/// Why a job stopped, so the UI can tell "log in again" from "quota reached".
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Failure {
    pub reason: FailReason,
    /// One sentence for the streamer, in the app's language.
    pub message: String,
    /// The raw error (claude's text, a stderr tail), for a "Details" toggle.
    pub detail: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub enum FailReason {
    /// Claude Code is logged out or its token expired.
    Login,
    /// The subscription's usage limit is reached.
    Quota,
    Claude,
    Factory,
}

impl Failure {
    fn factory(message: &str, detail: impl AsRef<str>) -> Failure {
        let detail = tail(detail.as_ref()).trim();
        Failure {
            reason: FailReason::Factory,
            message: message.to_owned(),
            detail: (!detail.is_empty()).then(|| detail.to_owned()),
        }
    }
}

/// Sorts claude's error text (a `result` or its stderr) into what the streamer can act on.
fn claude_failure(text: String) -> Failure {
    let lower = text.to_lowercase();
    let has = |keys: &[&str]| keys.iter().any(|k| lower.contains(k));
    let (reason, message) = if has(&["/login", "invalid api key", "oauth", "not logged in"]) {
        (
            FailReason::Login,
            tr(
                "Claude Code n'est plus connecté : reconnecte-toi, puis relance la VOD.",
                "Claude Code is no longer signed in: sign in again, then restart the VOD.",
            ),
        )
    } else if has(&["usage limit", "hit your limit", "rate limit"]) {
        (
            FailReason::Quota,
            tr(
                "Limite d'utilisation de Claude atteinte : réessaie plus tard, la VOD reprendra là où elle en était.",
                "Claude usage limit reached: try again later, the VOD will resume where it left off.",
            ),
        )
    } else {
        (
            FailReason::Claude,
            tr(
                "Claude Code s'est arrêté sur une erreur.",
                "Claude Code stopped on an error.",
            ),
        )
    };
    let detail = tail(&text).trim();
    Failure {
        reason,
        message: message.to_owned(),
        detail: (!detail.is_empty()).then(|| detail.to_owned()),
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum Event {
    /// `busy: false` ends every step: the user can type again.
    Phase {
        phase: Phase,
        busy: bool,
    },
    Step(Step),
    Say(String),
    /// A stderr line of a `factory` command.
    Progress(String),
    /// Something the user should know, though the step goes on.
    Warning(String),
    Quota {
        five_hour: f32,
        seven_day: f32,
    },
    /// The output of `factory moments`.
    Moments(Value),
    /// The VOD already has moments or clips: the user picks where to resume.
    Resume {
        moments: u32,
        clips: u32,
    },
    /// The output of `factory clips`.
    Clips(Value),
    Done {
        ok: bool,
        message: String,
        files: Vec<String>,
    },
}

/// Where a reopened VOD resumes, as passed to the skill (`--start <mode>`).
#[derive(Clone, Copy, Debug, PartialEq, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Start {
    /// A new selection; the old clips move to `previous/`.
    New,
    /// Back to the moment review.
    Moments,
    /// Straight to the finished clips.
    Clips,
}

impl Start {
    fn as_str(self) -> &'static str {
        match self {
            Start::New => "new",
            Start::Moments => "moments",
            Start::Clips => "clips",
        }
    }
}

pub type Sink = Arc<dyn Fn(Event) + Send + Sync>;

#[derive(Clone)]
pub struct Config {
    pub claude_bin: PathBuf,
    /// `factory` as a program and its leading arguments (`uv run python -m factory`).
    pub factory: (PathBuf, Vec<String>),
    /// Working directory of every child: holds `.claude/`, `factory/` and `work/`.
    pub project_dir: PathBuf,
    pub clips_dir: PathBuf,
    /// Set on every spawn, claude and `factory` alike.
    pub env: Vec<(String, String)>,
    /// Language of the messages, passed to `factory` and the skill.
    pub lang: Lang,
}

impl Config {
    /// `factory` is spawned fresh for each command with its settings in the environment.
    /// `UV_NO_SYNC` keeps `uv run` from re-syncing the env set up at first launch
    /// (it would drop the CUDA extra).
    pub fn for_tools(tools: &Tools, claude_bin: PathBuf, clips_dir: PathBuf) -> Config {
        let mut dirs = vec![tools.uv.parent().expect("uv has a parent").to_path_buf()];
        dirs.extend(tools.ffmpeg_dir.clone());
        dirs.extend(std::env::split_paths(
            &std::env::var_os("PATH").unwrap_or_default(),
        ));
        let path = std::env::join_paths(dirs).unwrap_or_default();
        let env = [
            ("FACTORY_HOME", tools.project_dir.as_path()),
            ("FACTORY_CLIPS", clips_dir.as_path()),
            ("TWITCH_DOWNLOADER", tools.downloader.as_path()),
            ("PATH", Path::new(&path)),
        ]
        .into_iter()
        .map(|(k, v)| (k.to_owned(), v.to_string_lossy().into_owned()))
        .chain([("UV_NO_SYNC".to_owned(), "1".to_owned())])
        // The Linux app runs Linux tools even inside WSL: factory must not convert paths.
        .chain(cfg!(unix).then(|| ("FACTORY_WSL".to_owned(), "0".to_owned())))
        .collect();
        Config {
            claude_bin,
            factory: (
                tools.uv.clone(),
                ["run", "python", "-m", "factory"]
                    .map(String::from)
                    .to_vec(),
            ),
            project_dir: tools.project_dir.clone(),
            clips_dir,
            env,
            lang: lang::current(),
        }
    }
}

pub struct Pipeline {
    inner: Arc<Inner>,
}

struct Inner {
    cfg: Config,
    sink: Sink,
    state: Mutex<State>,
    /// Manual commands run one at a time, in the order they came.
    edit_lock: Mutex<()>,
}

struct State {
    phase: Phase,
    busy: bool,
    cancelled: bool,
    child: Option<Running>,
    job: Option<Job>,
    lang: Lang,
    /// Manual commands (edit, undo, finish…) running or waiting their turn: no step starts meanwhile.
    manual: u32,
    /// Clips and moments edited or undone by hand since the last agent round, for the next round's message.
    hand_edited: BTreeSet<u32>,
}

enum Running {
    Claude(claude::Run),
    Factory(proc::Tree),
}

#[derive(Clone)]
struct Job {
    vod: String,
    twitch: Option<String>,
    work_dir: PathBuf,
    session: Option<String>,
    moments_shown: bool,
    /// The user's choice on a reopened VOD.
    start: Option<Start>,
    clips_shown: bool,
}

impl Job {
    /// Where a new session must pick the VOD up: the step on screen, never a new selection.
    fn round_start(&self) -> Option<Start> {
        if self.clips_shown {
            Some(Start::Clips)
        } else if self.moments_shown {
            Some(Start::Moments)
        } else {
            self.start.filter(|s| *s != Start::New)
        }
    }
}

/// How a step ends: the resting phase, and the `done` event when the job is over.
struct Outcome {
    phase: Phase,
    done: Option<Event>,
}

impl Outcome {
    fn rest(phase: Phase) -> Outcome {
        Outcome { phase, done: None }
    }

    fn done(message: String, files: Vec<String>) -> Outcome {
        Outcome {
            phase: Phase::Done,
            done: Some(Event::Done {
                ok: true,
                message,
                files,
            }),
        }
    }
}

struct FactoryOut {
    ok: bool,
    stdout: String,
    stderr: String,
}

enum Shown {
    Outcome(Outcome),
    Unavailable(String),
}

#[derive(Default)]
struct Turn {
    ok: bool,
    error: Option<String>,
    /// claude announced a session: a failed resume without one means the session is gone.
    session: bool,
    validate: bool,
    render: Option<Vec<u32>>,
    /// claude's last message, which says why it stopped when it did not render.
    said: Option<String>,
}

impl Pipeline {
    pub fn new(cfg: Config, sink: Sink) -> Pipeline {
        let state = State {
            phase: Phase::Idle,
            busy: false,
            cancelled: false,
            child: None,
            job: None,
            lang: cfg.lang,
            manual: 0,
            hand_edited: BTreeSet::new(),
        };
        Pipeline {
            inner: Arc::new(Inner {
                cfg,
                sink,
                state: Mutex::new(state),
                edit_lock: Mutex::new(()),
            }),
        }
    }

    /// The words of clip `id` (`factory subs <vod> <id> --json`).
    pub fn clip_words(&self, id: u32) -> Result<String, String> {
        self.queued(false, |vod| {
            vec!["subs".into(), vod, id.to_string(), "--json".into()]
        })
    }

    /// Applies a manual edit to clip `id` and returns its new card (`factory edit`).
    pub fn edit_clip(&self, id: u32, edit: String) -> Result<String, String> {
        let card = self.manual(|vod| vec!["edit".into(), vod, id.to_string(), edit])?;
        self.inner.lock().hand_edited.insert(id);
        Ok(card)
    }

    /// Moves the start and end of proposed moment `id` (validation, nothing rendered yet) and returns its new data
    /// with its new preview and still (`factory trim-moment`).
    pub fn trim_moment(&self, id: u32, start: f64, end: f64) -> Result<String, String> {
        let moment = self.manual(|vod| {
            vec![
                "trim-moment".into(),
                vod,
                id.to_string(),
                "--start".into(),
                start.to_string(),
                "--end".into(),
                end.to_string(),
            ]
        })?;
        self.inner.lock().hand_edited.insert(id);
        Ok(moment)
    }

    /// Undoes the last change to clip `id` and returns its card (`factory history undo`).
    pub fn undo_clip(&self, id: u32) -> Result<String, String> {
        let card = self.manual(|vod| vec!["history".into(), "undo".into(), vod, id.to_string()])?;
        self.inner.lock().hand_edited.insert(id);
        Ok(card)
    }

    /// Ends the review: the versions from before it go to `previous/`, the history goes.
    pub fn finish_review(&self) -> Result<(), String> {
        self.manual(|vod| vec!["history".into(), "finish".into(), vod])
            .map(|_| ())
    }

    /// The app closes: ends the review of the current VOD, unless a step or a manual command
    /// still runs (the next opening of the VOD finishes its leftover history then).
    pub fn finish_on_exit(&self) {
        let vod = {
            let st = self.inner.lock();
            if st.busy || st.manual > 0 {
                return;
            }
            match st.job.as_ref() {
                Some(job) => job.vod.clone(),
                None => return,
            }
        };
        let _ = self
            .inner
            .untracked(&["history".into(), "finish".into(), vod]);
    }

    /// Runs a `factory` command for the current job's VOD outside any step: refused while a
    /// step runs, queued behind the other manual commands, not killed by `cancel`, silent.
    /// Its stdout, or the end of its stderr.
    fn manual(&self, args: impl FnOnce(String) -> Vec<String>) -> Result<String, String> {
        self.queued(true, args)
    }

    /// `changes`: the command changes the VOD's files, so no step starts until it ends (a mere read holds up nothing).
    fn queued(
        &self,
        changes: bool,
        args: impl FnOnce(String) -> Vec<String>,
    ) -> Result<String, String> {
        let vod = {
            let mut st = self.inner.lock();
            if st.busy {
                return Err(busy().into());
            }
            let vod = st.job.as_ref().ok_or(no_conversation())?.vod.clone();
            if changes {
                st.manual += 1;
            }
            vod
        };
        let _running = changes.then(|| ManualRun(&self.inner));
        let _turn = self
            .inner
            .edit_lock
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        self.inner.untracked(&args(vod))
    }

    /// Prepares the VOD, then starts the conversation, or offers the choice of where to resume
    /// (`Event::Resume`) when the VOD's work cache already has moments or rendered clips.
    pub fn start_job(
        &self,
        vod: String,
        twitch: Option<String>,
        opts: StartOptions,
    ) -> Result<(), String> {
        self.spawn(move |inner| inner.run_job(vod, twitch, opts))
    }

    /// The VOD's duration in seconds, for the VOD screen; `None` when it cannot be read.
    pub fn vod_duration(&self, vod: String) -> Option<f64> {
        let out = self.inner.untracked(&["duration".to_owned(), vod]).ok()?;
        out.trim().parse().ok()
    }

    /// Sends the user's message to the conversation.
    pub fn send_message(&self, text: String) -> Result<(), String> {
        self.send(text, None, None)
    }

    pub fn confirm_selection(&self, ids: Vec<u32>) -> Result<(), String> {
        // Editing starts now: announcing busy in the Validating phase would keep the app on that screen.
        let message = selection_message(&ids);
        self.send(message, Some(Phase::Editing), Some(ids))
    }

    /// Acts on the user's choice for a VOD with earlier work (after `Event::Resume`).
    pub fn resume_job(&self, start: Start) -> Result<(), String> {
        {
            let st = self.inner.lock();
            if st.busy {
                return Err(busy().into());
            }
            if st.job.is_none() {
                return Err(no_conversation().into());
            }
        }
        self.spawn(move |inner| inner.resume(start))
    }

    /// `phase`: the phase the turn starts in, when it is not the current one.
    /// `kept`: the ids of a confirmed selection.
    fn send(
        &self,
        text: String,
        phase: Option<Phase>,
        kept: Option<Vec<u32>>,
    ) -> Result<(), String> {
        let (session, start, retire, review) = {
            let st = self.inner.lock();
            if st.busy {
                return Err(busy().into());
            }
            if st.manual > 0 {
                return Err(rendering().into());
            }
            let job = st.job.as_ref().ok_or(no_conversation())?;
            // On a reopened VOD, the clips of moments left out leave the review.
            let retire = kept.filter(|_| job.start.is_some());
            (
                job.session.clone(),
                job.round_start(),
                retire,
                job.clips_shown.then(|| job.vod.clone()),
            )
        };
        // Without a session, a reopened VOD gets one on the first message.
        if session.is_none() && start.is_none() {
            return Err(no_conversation().into());
        }
        self.spawn(move |inner| {
            match phase {
                Some(phase) => inner.set_phase(phase),
                // A chat turn keeps the phase, so set_phase would not announce it: say we are busy.
                None => inner.emit(Event::Phase {
                    phase: inner.current_phase(),
                    busy: true,
                }),
            }
            let mut text = not_a_flag(one_line(&text));
            if let Some(ids) = retire {
                inner.retire(Some(&ids))?;
                if inner.cancelled() {
                    return Ok(Outcome::rest(Phase::Idle));
                }
            }
            let edited = std::mem::take(&mut inner.lock().hand_edited);
            text.push_str(&hand_edited_note(&edited));
            let Some(vod) = review else {
                return inner.round(text, session, start);
            };
            // A review round: every clip gets an undo entry, kept only for the clips it changed.
            if let Err(e) = inner.history("snapshot", &vod) {
                inner.emit(Event::Warning(format!(
                    "{} {e}",
                    tr(
                        "Certains clips ne pourront pas être annulés après cette série :",
                        "Some clips cannot be undone after this round:",
                    )
                )));
            }
            let outcome = inner.round(text, session, start);
            inner.history_quietly("prune", &vod);
            outcome
        })
    }

    /// Kills whatever runs (claude, ffmpeg, python…). The work cache and the session stay,
    /// so starting the same VOD again picks up where it was.
    pub fn cancel(&self) {
        let mut st = self.inner.lock();
        if !st.busy {
            return;
        }
        st.cancelled = true;
        match st.child.as_mut() {
            Some(Running::Claude(run)) => run.cancel(),
            Some(Running::Factory(tree)) => tree.kill(),
            None => {}
        }
    }

    /// Language of the messages from the next spawn on (a running job keeps its own).
    pub fn set_lang(&self, lang: Lang) {
        self.inner.lock().lang = lang;
    }

    /// Where the clips land.
    pub fn output_dir(&self) -> PathBuf {
        self.inner.cfg.clips_dir.clone()
    }

    fn spawn(
        &self,
        work: impl FnOnce(&Inner) -> Result<Outcome, Failure> + Send + 'static,
    ) -> Result<(), String> {
        {
            let mut st = self.inner.lock();
            if st.busy {
                return Err(busy().into());
            }
            if st.manual > 0 {
                return Err(rendering().into());
            }
            st.busy = true;
            st.cancelled = false;
        }
        let inner = self.inner.clone();
        thread::spawn(move || {
            let result = work(&inner);
            let outcome = if inner.lock().cancelled {
                Outcome::rest(Phase::Idle)
            } else {
                result.unwrap_or_else(|e| Outcome::rest(Phase::Failed(e)))
            };
            {
                let mut st = inner.lock();
                st.busy = false;
                st.child = None;
                st.phase = outcome.phase.clone();
            }
            if let Some(done) = outcome.done {
                (inner.sink)(done);
            }
            (inner.sink)(Event::Phase {
                phase: outcome.phase,
                busy: false,
            });
        });
        Ok(())
    }
}

fn no_conversation() -> &'static str {
    tr(
        "Aucune conversation en cours : choisis d'abord une VOD.",
        "No conversation in progress: pick a VOD first.",
    )
}

fn rendering() -> &'static str {
    tr(
        "Un clip est en cours de rendu : attends qu'il finisse.",
        "A clip is rendering: wait for it to finish.",
    )
}

/// Counts a manual command from its queueing to its end.
struct ManualRun<'a>(&'a Inner);

impl Drop for ManualRun<'_> {
    fn drop(&mut self) {
        self.0.lock().manual -= 1;
    }
}

/// What the agent is told of the clips edited by hand since its last round (English, for claude).
fn hand_edited_note(ids: &BTreeSet<u32>) -> String {
    if ids.is_empty() {
        return String::new();
    }
    let ids: Vec<String> = ids.iter().map(u32::to_string).collect();
    format!(" Edited by hand since the last round: {}.", ids.join(", "))
}

fn busy() -> &'static str {
    tr(
        "Une étape est déjà en cours : attends qu'elle finisse ou annule-la.",
        "A step is already running: wait for it to finish or cancel it.",
    )
}

impl Inner {
    fn lock(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn emit(&self, event: Event) {
        (self.sink)(event);
    }

    fn set_phase(&self, phase: Phase) {
        {
            let mut st = self.lock();
            if st.phase == phase {
                return;
            }
            st.phase = phase.clone();
        }
        self.emit(Event::Phase { phase, busy: true });
    }

    fn cancelled(&self) -> bool {
        self.lock().cancelled
    }

    fn lang(&self) -> Lang {
        self.lock().lang
    }

    fn current_phase(&self) -> Phase {
        self.lock().phase.clone()
    }

    fn job(&self) -> Job {
        self.lock().job.clone().expect("a job is running")
    }

    fn run_job(
        &self,
        vod: String,
        twitch: Option<String>,
        opts: StartOptions,
    ) -> Result<Outcome, Failure> {
        let previous = {
            let mut st = self.lock();
            st.hand_edited.clear();
            st.job.as_ref().map(|job| job.vod.clone())
        };
        // Starting another VOD ends the review of the previous one.
        if let Some(previous) = previous.filter(|p| *p != vod) {
            self.history_quietly("finish", &previous);
        }
        self.set_phase(Phase::Preparing);
        let out = self.factory(&prepare_args(&vod, twitch.as_deref(), &opts))?;
        if self.cancelled() {
            return Ok(Outcome::rest(Phase::Idle));
        }
        if !out.ok {
            return Err(Failure::factory(
                tr(
                    "La préparation de la VOD a échoué.",
                    "Preparing the VOD failed.",
                ),
                &out.stderr,
            ));
        }
        let work_dir = parse_work_dir(&out.stdout).ok_or_else(|| {
            Failure::factory(
                tr(
                    "La préparation n'a pas indiqué son dossier de travail.",
                    "The preparation did not report its work folder.",
                ),
                &out.stdout,
            )
        })?;
        // A review the app never finished (a crash) ends before the VOD is reopened.
        self.history_quietly("finish", &vod);
        self.lock().job = Some(Job {
            vod: vod.clone(),
            twitch: twitch.clone(),
            work_dir: work_dir.clone(),
            session: None,
            moments_shown: false,
            start: None,
            clips_shown: false,
        });
        let out = self.factory(&["clips".to_owned(), vod.clone()])?;
        if self.cancelled() {
            return Ok(Outcome::rest(Phase::Idle));
        }
        let earlier = out
            .ok
            .then(|| serde_json::from_str::<Value>(&out.stdout).ok())
            .flatten()
            .ok_or_else(|| {
                Failure::factory(
                    tr(
                        "Impossible de lire le travail déjà fait sur cette VOD.",
                        "Cannot read the work already done on this VOD.",
                    ),
                    if out.ok { &out.stdout } else { &out.stderr },
                )
            })?;
        let moments = earlier["moments"].as_u64().unwrap_or(0) as u32;
        let clips = earlier["clips"].as_array().map_or(0, |c| c.len()) as u32;
        if moments > 0 || clips > 0 {
            // The user picks where to resume; the first message then opens a session.
            self.emit(Event::Resume { moments, clips });
            return Ok(Outcome::rest(Phase::Choosing));
        }
        self.set_phase(Phase::Selecting);
        self.converse(
            start_prompt(&vod, twitch.as_deref(), self.lang(), None),
            None,
        )
    }

    /// Acts on the choice made after `Event::Resume`.
    fn resume(&self, start: Start) -> Result<Outcome, Failure> {
        self.lock().job.as_mut().expect("job").start = Some(start);
        // No session yet: the first message starts one at the chosen step (`bootstrap`).
        let job = self.job();
        match start {
            Start::Clips => {
                self.emit(Event::Phase {
                    phase: self.current_phase(),
                    busy: true,
                });
                match self.show_clips()? {
                    Shown::Outcome(outcome) => Ok(outcome),
                    _ if self.cancelled() => Ok(Outcome::rest(Phase::Idle)),
                    Shown::Unavailable(stderr) => {
                        Err(Failure::factory(cannot_read_clips(), stderr))
                    }
                }
            }
            Start::Moments => {
                // As when a VOD was reopened before: the previews are made under Preparing.
                self.set_phase(Phase::Preparing);
                match self.show_moments()? {
                    Shown::Outcome(outcome) => Ok(outcome),
                    _ if self.cancelled() => Ok(Outcome::rest(Phase::Idle)),
                    Shown::Unavailable(stderr) => Err(Failure::factory(
                        tr(
                            "Impossible de lire les moments proposés.",
                            "Cannot read the proposed moments.",
                        ),
                        stderr,
                    )),
                }
            }
            Start::New => {
                self.set_phase(Phase::Selecting);
                self.retire(None)?;
                if self.cancelled() {
                    return Ok(Outcome::rest(Phase::Idle));
                }
                {
                    let mut st = self.lock();
                    let job = st.job.as_mut().expect("job");
                    job.moments_shown = false;
                    job.clips_shown = false;
                }
                let prompt = start_prompt(
                    &job.vod,
                    job.twitch.as_deref(),
                    self.lang(),
                    Some(Start::New),
                );
                self.converse(prompt, None)
            }
        }
    }

    /// The user's message, through `session`, or a new session opened at `start` without one.
    fn round(
        &self,
        text: String,
        session: Option<String>,
        start: Option<Start>,
    ) -> Result<Outcome, Failure> {
        let session = match session {
            Some(session) => session,
            None => match self.bootstrap(start.expect("checked in send"))? {
                Some(session) => session,
                None => return Ok(Outcome::rest(Phase::Idle)),
            },
        };
        self.converse(text, Some(session))
    }

    /// Runs `factory history <action> <vod>`; a failure only shows as a progress line.
    fn history_quietly(&self, action: &str, vod: &str) {
        if let Err(e) = self.history(action, vod) {
            self.emit(Event::Progress(e));
        }
    }

    fn history(&self, action: &str, vod: &str) -> Result<String, String> {
        self.untracked(&["history".to_owned(), action.to_owned(), vod.to_owned()])
    }

    /// Runs a `factory` command `cancel` does not kill, without progress lines: its stdout,
    /// or the end of its stderr.
    fn untracked(&self, args: &[String]) -> Result<String, String> {
        let out = self.run_factory(args, false).map_err(|f| match f.detail {
            Some(detail) => format!("{} {detail}", f.message),
            None => f.message,
        })?;
        if out.ok {
            return Ok(out.stdout.trim_end().to_owned());
        }
        let why = tail(&out.stderr).trim();
        Err(if why.is_empty() {
            tr("VOD to Clips a échoué.", "VOD to Clips failed.").to_owned()
        } else {
            why.to_owned()
        })
    }

    /// Moves this VOD's rendered clips to `previous/`, all of them or all but `keep`.
    fn retire(&self, keep: Option<&[u32]>) -> Result<(), Failure> {
        let mut args = vec!["retire".to_owned(), self.job().vod];
        if let Some(ids) = keep {
            let ids: Vec<String> = ids.iter().map(u32::to_string).collect();
            args.extend(["--except".to_owned(), ids.join(",")]);
        }
        let out = self.factory(&args)?;
        if out.ok || self.cancelled() {
            return Ok(());
        }
        Err(Failure::factory(
            tr(
                "Impossible de mettre de côté les anciens clips.",
                "Cannot set the old clips aside.",
            ),
            &out.stderr,
        ))
    }

    /// A first turn that gives a reopened VOD a session, at the step `start` says.
    /// `None` when cancelled.
    fn bootstrap(&self, start: Start) -> Result<Option<String>, Failure> {
        let job = self.job();
        let prompt = start_prompt(&job.vod, job.twitch.as_deref(), self.lang(), Some(start));
        let turn = self.claude_turn(&prompt, None)?;
        if self.cancelled() {
            return Ok(None);
        }
        if !turn.ok {
            return Err(claude_failure(turn.error.unwrap_or_default()));
        }
        match self.job().session {
            Some(session) => Ok(Some(session)),
            None => Err(claude_failure(
                tr(
                    "Claude Code n'a pas ouvert de conversation.",
                    "Claude Code did not open a conversation.",
                )
                .into(),
            )),
        }
    }

    /// One user message, then as many turns as renders require.
    fn converse(&self, mut prompt: String, mut resume: Option<String>) -> Result<Outcome, Failure> {
        let mut files: Vec<String> = Vec::new();
        let mut rendered = false;
        let mut restarted = false;
        loop {
            let turn = self.claude_turn(&prompt, resume.as_deref())?;
            if self.cancelled() {
                return Ok(Outcome::rest(Phase::Idle));
            }
            if !turn.ok {
                // Any other early exit (crash, auth error) must not throw the conversation away.
                let gone = turn
                    .error
                    .as_deref()
                    .is_some_and(|e| e.contains("No conversation found"));
                if resume.is_some() && !turn.session && gone && !restarted {
                    // The stored session is gone (expired, other account): start a new one.
                    restarted = true;
                    let job = self.forget_session();
                    self.emit(Event::Progress(
                        tr(
                            "La conversation précédente n'existe plus : j'en commence une nouvelle.",
                            "The previous conversation no longer exists: starting a new one.",
                        )
                            .into(),
                    ));
                    match job.round_start() {
                        // Moments or clips on screen: the new session picks the VOD up at that
                        // step, then gets the same message.
                        Some(start) => match self.bootstrap(start) {
                            Ok(Some(session)) => resume = Some(session),
                            Ok(None) => return Ok(Outcome::rest(Phase::Idle)),
                            Err(failure) => return self.stopped(failure, files),
                        },
                        None => {
                            self.set_phase(Phase::Selecting);
                            prompt =
                                start_prompt(&job.vod, job.twitch.as_deref(), self.lang(), None);
                            resume = None;
                        }
                    }
                    continue;
                }
                return self.stopped(claude_failure(turn.error.unwrap_or_default()), files);
            }
            resume = self.job().session;
            if let Some(ids) = turn.render {
                (prompt, rendered) = self.render(&ids, &mut files)?;
                if self.cancelled() {
                    return Ok(Outcome::rest(Phase::Idle));
                }
                continue;
            }
            // After a render, or a review round that changed no video (a title), the clips
            // are shown for review.
            if rendered || self.job().clips_shown {
                let job = self.job();
                if job.clips_shown {
                    // A review round ends here: prune first, or the cards would count undo steps
                    // for entries prune is about to drop (`send` prunes again on the other paths).
                    self.history_quietly("prune", &job.vod);
                }
                match self.show_clips()? {
                    Shown::Outcome(outcome) => return Ok(outcome),
                    _ if self.cancelled() => return Ok(Outcome::rest(Phase::Idle)),
                    Shown::Unavailable(_) if rendered => {
                        let n = files.len();
                        let message = tr_fmt!("{n} clip(s) prêt(s).", "{n} clip(s) ready.");
                        return Ok(Outcome::done(message, files));
                    }
                    Shown::Unavailable(stderr) => {
                        return Err(Failure::factory(cannot_read_clips(), stderr));
                    }
                }
            }
            // The selection is confirmed: a turn that ends without rendering is stuck, and
            // showing the moments again would look as if the validation had been forgotten.
            if self.current_phase() == Phase::Editing {
                let failure = Failure {
                    reason: FailReason::Claude,
                    message: tr(
                        "Claude s'est arrêté avant de faire les clips.",
                        "Claude stopped before making the clips.",
                    )
                    .into(),
                    detail: turn.said,
                };
                return self.stopped(failure, files);
            }
            // Once shown, the moments are refreshed after every turn: a chat message may
            // have added a moment or moved one.
            // A skill that found nothing worth proposing writes an empty moments.json and stops
            // without the validate step: show it too, or the UI has nothing to rest on.
            let job = self.job();
            if turn.validate || job.moments_shown || job.work_dir.join("moments.json").exists() {
                match self.show_moments()? {
                    Shown::Outcome(outcome) => return Ok(outcome),
                    Shown::Unavailable(stderr) if turn.validate => {
                        return Err(Failure::factory(
                            tr(
                                "Impossible de lire les moments proposés.",
                                "Cannot read the proposed moments.",
                            ),
                            stderr,
                        ));
                    }
                    // Claude asked something before proposing moments.
                    Shown::Unavailable(_) => {}
                }
            }
            return Ok(Outcome::rest(self.current_phase()));
        }
    }

    /// Claude stopped early: the clips already rendered are kept, otherwise the job fails.
    fn stopped(&self, failure: Failure, files: Vec<String>) -> Result<Outcome, Failure> {
        if files.is_empty() {
            return Err(failure);
        }
        let (n, why) = (files.len(), &failure.message);
        let message = tr_fmt!(
            "{n} clip(s) prêt(s), mais Claude s'est arrêté avant la fin. {why}",
            "{n} clip(s) ready, but Claude stopped before the end. {why}"
        );
        Ok(Outcome::done(message, files))
    }

    /// Renders `ids` and returns the message for claude, and whether every clip rendered.
    fn render(&self, ids: &[u32], files: &mut Vec<String>) -> Result<(String, bool), Failure> {
        self.set_phase(Phase::Rendering);
        let ids_arg = ids.iter().map(u32::to_string).collect::<Vec<_>>().join(",");
        let out = self.factory(&[
            "render".to_owned(),
            self.job().vod,
            "--ids".to_owned(),
            ids_arg,
        ])?;
        self.set_phase(Phase::Editing);
        let clips = parse_clips(&out.stdout);
        for (_, file) in &clips {
            if !files.contains(file) {
                files.push(file.clone());
            }
        }
        if out.ok {
            let list: Vec<&str> = clips.iter().map(|(_, f)| f.as_str()).collect();
            return Ok((format!("Render done: {}", list.join(", ")), true));
        }
        let mut message = format!("Render failed: {}", one_line(tail(&out.stderr)));
        if !clips.is_empty() {
            let done: Vec<String> = clips.iter().map(|(id, _)| id.to_string()).collect();
            message.push_str(&format!(" (already rendered: {})", done.join(", ")));
        }
        Ok((message, false))
    }

    /// Runs `factory moments` and shows its output. `Unavailable` (with the command's stderr)
    /// when there are no moments yet or the command was cancelled.
    fn show_moments(&self) -> Result<Shown, Failure> {
        let out = self.factory(&["moments".to_owned(), self.job().vod])?;
        if !out.ok || self.cancelled() {
            return Ok(Shown::Unavailable(out.stderr));
        }
        let payload: Value = serde_json::from_str(&out.stdout).map_err(|e| {
            Failure::factory(
                tr(
                    "Les moments proposés sont illisibles.",
                    "The proposed moments are unreadable.",
                ),
                e.to_string(),
            )
        })?;
        let empty = payload["moments"].as_array().is_none_or(|m| m.is_empty());
        self.lock().job.as_mut().expect("job").moments_shown = true;
        self.emit(Event::Moments(payload));
        Ok(Shown::Outcome(if empty {
            Outcome::done(no_moments().into(), Vec::new())
        } else {
            Outcome::rest(Phase::Validating)
        }))
    }

    /// Runs `factory clips` and shows its output for review. `Unavailable` (with the
    /// command's stderr) when it fails or was cancelled.
    fn show_clips(&self) -> Result<Shown, Failure> {
        let out = self.factory(&["clips".to_owned(), self.job().vod])?;
        if !out.ok || self.cancelled() {
            return Ok(Shown::Unavailable(out.stderr));
        }
        let payload: Value = serde_json::from_str(&out.stdout)
            .map_err(|e| Failure::factory(cannot_read_clips(), e.to_string()))?;
        self.lock().job.as_mut().expect("job").clips_shown = true;
        self.emit(Event::Clips(payload));
        Ok(Shown::Outcome(Outcome::rest(Phase::Reviewing)))
    }

    fn claude_turn(&self, prompt: &str, resume: Option<&str>) -> Result<Turn, Failure> {
        let job = self.job();
        let mut extra_dirs = vec![self.cfg.clips_dir.clone()];
        if let Some(dir) = Path::new(&job.vod).parent() {
            extra_dirs.insert(0, dir.to_path_buf());
        }
        let cfg = RunConfig {
            claude_bin: self.cfg.claude_bin.clone(),
            project_dir: self.cfg.project_dir.clone(),
            extra_dirs,
            env: self
                .cfg
                .env
                .iter()
                .cloned()
                .chain([("FACTORY_LANG".to_owned(), self.lang().code().to_owned())])
                .collect(),
        };
        let (run, rx) = claude::start(&cfg, prompt, resume).map_err(|e| Failure {
            reason: FailReason::Claude,
            message: tr(
                "Impossible de lancer Claude Code.",
                "Cannot start Claude Code.",
            )
            .into(),
            detail: Some(e.to_string()),
        })?;
        self.track(Running::Claude(run));
        let mut turn = Turn::default();
        for event in rx {
            match event {
                UiEvent::Session(id) => {
                    turn.session = true;
                    self.set_session(id);
                }
                UiEvent::Say(text) => {
                    turn.said = Some(text.clone());
                    self.emit(Event::Say(text));
                }
                UiEvent::Step(step) => {
                    self.emit(Event::Step(step));
                    match step {
                        Step::Select | Step::Layouts => self.set_phase(Phase::Selecting),
                        Step::Validate => turn.validate = true,
                        Step::Edit | Step::Subtitles => self.set_phase(Phase::Editing),
                    }
                }
                UiEvent::RenderRequest(ids) => turn.render = Some(ids),
                UiEvent::Quota {
                    five_hour,
                    seven_day,
                } => self.emit(Event::Quota {
                    five_hour,
                    seven_day,
                }),
                UiEvent::Finished { ok, error } => {
                    turn.ok = ok;
                    turn.error = error;
                }
            }
        }
        self.lock().child = None;
        Ok(turn)
    }

    /// Makes `child` the one `cancel` kills; kills it at once if cancel came first.
    fn track(&self, mut child: Running) {
        let mut st = self.lock();
        if st.cancelled {
            match &mut child {
                Running::Claude(run) => run.cancel(),
                Running::Factory(tree) => tree.kill(),
            }
        }
        st.child = Some(child);
    }

    /// Drops the session id and returns the job.
    fn forget_session(&self) -> Job {
        let mut st = self.lock();
        let job = st.job.as_mut().expect("a job is running");
        job.session = None;
        job.clone()
    }

    fn set_session(&self, id: String) {
        let mut st = self.lock();
        let Some(job) = st.job.as_mut() else { return };
        if job.session.as_deref() == Some(id.as_str()) {
            return;
        }
        job.session = Some(id);
    }

    /// Runs one `factory` command; its stderr lines are forwarded as progress.
    fn factory(&self, args: &[String]) -> Result<FactoryOut, Failure> {
        self.run_factory(args, true)
    }

    /// Runs one `factory` command. `track`: `cancel` kills it and its stderr lines are
    /// forwarded as progress.
    fn run_factory(&self, args: &[String], track: bool) -> Result<FactoryOut, Failure> {
        let (program, lead) = &self.cfg.factory;
        let mut cmd = proc::hidden(program);
        cmd.args(lead)
            .args(args)
            .current_dir(&self.cfg.project_dir)
            .env("PYTHONUTF8", "1")
            .envs(self.cfg.env.iter().map(|(k, v)| (k, v)))
            .env("FACTORY_LANG", self.lang().code())
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        let (mut child, tree) = proc::spawn_tree(&mut cmd).map_err(|e| {
            Failure::factory(
                tr(
                    "Impossible de lancer VOD to Clips.",
                    "Cannot start VOD to Clips.",
                ),
                e.to_string(),
            )
        })?;
        // Untracked, the tree lives until the child is done.
        let _tree = if track {
            self.track(Running::Factory(tree));
            None
        } else {
            Some(tree)
        };
        let mut stdout = child.stdout.take().expect("piped stdout");
        let reader = thread::spawn(move || {
            let mut buf = Vec::new();
            let _ = stdout.read_to_end(&mut buf);
            String::from_utf8_lossy(&buf).into_owned()
        });
        let mut stderr = Vec::new();
        for line in BufReader::new(child.stderr.take().expect("piped stderr")).split(b'\n') {
            let Ok(line) = line else { break };
            let line = String::from_utf8_lossy(&line).trim_end().to_owned();
            if !line.is_empty() {
                if track {
                    self.emit(Event::Progress(line.clone()));
                }
                stderr.push(line);
            }
        }
        let status = child.wait();
        if track {
            self.lock().child = None;
        }
        Ok(FactoryOut {
            ok: status.is_ok_and(|s| s.success()),
            stdout: reader.join().unwrap_or_default(),
            stderr: stderr.join("\n"),
        })
    }
}

fn cannot_read_clips() -> &'static str {
    tr(
        "Impossible de lire les clips terminés.",
        "Cannot read the finished clips.",
    )
}

/// What the streamer gave on the VOD screen besides the file and the Twitch link.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct StartOptions {
    /// Free-text instructions for the agents; `prepare` writes them to the work dir.
    pub instructions: Option<String>,
    /// The part of the file to process, in seconds; `None` = its start / end.
    pub from: Option<f64>,
    pub to: Option<f64>,
}

/// `factory prepare`'s arguments. The instructions are one `--instructions=…` element: never through a shell or a
/// batch file, and text starting with `-` is not read as a flag.
fn prepare_args(vod: &str, twitch: Option<&str>, opts: &StartOptions) -> Vec<String> {
    let mut args = vec!["prepare".to_owned(), vod.to_owned()];
    if let Some(link) = twitch {
        args.extend(["--twitch".to_owned(), link.to_owned()]);
    }
    if let Some(from) = opts.from {
        args.extend(["--from".to_owned(), format!("{from:.3}")]);
    }
    if let Some(to) = opts.to {
        args.extend(["--to".to_owned(), format!("{to:.3}")]);
    }
    if let Some(text) = &opts.instructions {
        args.push(format!("--instructions={text}"));
    }
    args
}

fn start_prompt(vod: &str, twitch: Option<&str>, lang: Lang, start: Option<Start>) -> String {
    let mut flags = format!(" --gui --lang {}", lang.code());
    if let Some(start) = start {
        flags.push_str(&format!(" --start {}", start.as_str()));
    }
    match twitch {
        Some(link) => format!("/clips \"{vod}\" {link}{flags}"),
        None => format!("/clips \"{vod}\"{flags}"),
    }
}

fn tail(s: &str) -> &str {
    let mut start = s.len().saturating_sub(ERROR_TAIL);
    while !s.is_char_boundary(start) {
        start += 1;
    }
    &s[start..]
}

/// A prompt on one line: npm's `claude.cmd` is a batch file, which cannot take a newline
/// in an argument.
fn one_line(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// claude parses a leading dash as one of its own options.
fn not_a_flag(text: String) -> String {
    if text.starts_with('-') {
        format!(" {text}")
    } else {
        text
    }
}

fn selection_message(ids: &[u32]) -> String {
    let ids: Vec<String> = ids.iter().map(u32::to_string).collect();
    format!("keep {}", ids.join(", "))
}

/// The work directory `factory prepare` prints last (`Work dir: <dir>`).
fn parse_work_dir(stdout: &str) -> Option<PathBuf> {
    stdout
        .lines()
        .rev()
        .find_map(|l| l.trim().strip_prefix("Work dir: "))
        .map(PathBuf::from)
}

/// The `clip <id>: <file>` lines of `factory render`.
fn parse_clips(stdout: &str) -> Vec<(u32, String)> {
    stdout
        .lines()
        .filter_map(|l| {
            let (id, file) = l.trim().strip_prefix("clip ")?.split_once(": ")?;
            Some((id.parse().ok()?, file.to_owned()))
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;
    use std::sync::mpsc::{self, Receiver};
    use std::time::Duration;

    fn fixtures() -> PathBuf {
        Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures")
    }

    fn script(name: &str) -> PathBuf {
        fixtures().join(if cfg!(windows) {
            format!("{name}.cmd")
        } else {
            format!("{name}.sh")
        })
    }

    /// A temp work dir, the logs both fakes write to, and the config pointing at them.
    struct Env {
        dir: tempfile::TempDir,
        cfg: Config,
    }

    impl Env {
        fn new(vars: &[(&str, &str)]) -> Env {
            let dir = tempfile::tempdir().unwrap();
            let work = dir.path().join("work").join("vod");
            std::fs::create_dir_all(&work).unwrap();
            let log = dir.path().join("log.txt");
            let moments = dir.path().join("moments.json");
            std::fs::write(
                &moments,
                r#"{"vod":"x","offset":null,"moments":[{"id":1,"hook":"Ça part en vrille"}]}"#,
            )
            .unwrap();
            let mut env: Vec<(String, String)> = vec![
                ("FAKE_WORK_DIR".into(), path_str(&work)),
                ("FAKE_MOMENTS".into(), path_str(&moments)),
                ("FAKE_FACTORY_LOG".into(), path_str(&log)),
                ("FAKE_ARGS_LOG".into(), path_str(&log)),
                (
                    "FAKE_FIXTURE".into(),
                    path_str(&fixtures().join("stream_turn2.jsonl")),
                ),
                ("FAKE_ARGV_LOGGER".into(), path_str(&argv_logger())),
            ];
            for (k, v) in vars {
                env.retain(|(key, _)| key != k);
                env.push((k.to_string(), v.to_string()));
            }
            let cfg = Config {
                claude_bin: script("fake_claude"),
                factory: (script("fake_factory"), Vec::new()),
                project_dir: dir.path().to_path_buf(),
                clips_dir: dir.path().join("clips"),
                env,
                lang: Lang::Fr,
            };
            Env { dir, cfg }
        }

        fn work(&self) -> PathBuf {
            self.dir.path().join("work").join("vod")
        }

        fn log(&self) -> String {
            std::fs::read_to_string(self.dir.path().join("log.txt")).unwrap_or_default()
        }

        /// The `prompt|resumed session` lines the fake claude logged.
        fn claude_calls(&self) -> Vec<String> {
            self.log()
                .lines()
                .filter(|l| l.contains('|'))
                .map(String::from)
                .collect()
        }

        /// Makes the fake `factory clips` print `json`.
        fn set_clips(&mut self, json: &str) {
            let file = self.dir.path().join("clips.json");
            std::fs::write(&file, json).unwrap();
            self.cfg.env.push(("FAKE_CLIPS".into(), path_str(&file)));
        }

        fn pipeline(&self) -> (Pipeline, Receiver<Event>) {
            let (tx, rx) = mpsc::channel();
            let tx = std::sync::Mutex::new(tx);
            let sink: Sink = Arc::new(move |e| {
                let _ = tx.lock().unwrap().send(e);
            });
            (Pipeline::new(self.cfg.clone(), sink), rx)
        }
    }

    /// `examples/argv_log.rs`, built by `cargo test` into `target/<profile>/examples/`.
    fn argv_logger() -> PathBuf {
        let name = if cfg!(windows) {
            "argv_log.exe"
        } else {
            "argv_log"
        };
        let exe = std::env::current_exe().unwrap();
        find_example(&exe, name)
            .unwrap_or_else(|| panic!("{name} not found above {}", exe.display()))
    }

    /// The first `examples/<name>` in a parent of the test binary: the binary sits in
    /// `target/<profile>/deps/` up to Cargo 1.9x, in `target/<profile>/build/<pkg>/<hash>/out/` since.
    fn find_example(exe: &Path, name: &str) -> Option<PathBuf> {
        exe.ancestors()
            .skip(1)
            .map(|dir| dir.join("examples").join(name))
            .find(|p| p.is_file())
    }

    #[test]
    fn example_is_found_from_either_test_binary_layout() {
        let target = tempfile::tempdir().unwrap();
        let profile = target.path().join("debug");
        let logger = profile.join("examples").join("argv_log");
        std::fs::create_dir_all(logger.parent().unwrap()).unwrap();
        std::fs::write(&logger, "").unwrap();
        for exe in [
            profile.join("deps").join("lib-1"),
            profile
                .join("build")
                .join("pkg")
                .join("1")
                .join("out")
                .join("lib-1"),
        ] {
            assert_eq!(
                find_example(&exe, "argv_log"),
                Some(logger.clone()),
                "{}",
                exe.display()
            );
        }
    }

    fn path_str(p: &Path) -> String {
        p.to_string_lossy().into_owned()
    }

    fn vod() -> String {
        if cfg!(windows) {
            r"D:\Mes VODs\été 2026.mp4".into()
        } else {
            "/mnt/d/Mes VODs/été 2026.mp4".into()
        }
    }

    /// Events up to and including the first resting phase (the end of a step).
    fn until_rest(rx: &Receiver<Event>) -> Vec<Event> {
        let mut events = Vec::new();
        loop {
            let e = rx
                .recv_timeout(Duration::from_secs(15))
                .unwrap_or_else(|_| panic!("no resting phase, got {events:?}"));
            let rest = matches!(e, Event::Phase { busy: false, .. });
            events.push(e);
            if rest {
                return events;
            }
        }
    }

    fn phases(events: &[Event]) -> Vec<Phase> {
        events
            .iter()
            .filter_map(|e| match e {
                Event::Phase { phase, .. } => Some(phase.clone()),
                _ => None,
            })
            .collect()
    }

    /// The session id the running job holds.
    fn session(p: &Pipeline) -> Option<String> {
        p.inner.lock().job.as_ref().and_then(|j| j.session.clone())
    }

    fn last_phase(events: &[Event]) -> Phase {
        phases(events).pop().unwrap()
    }

    #[test]
    fn prepare_runs_before_claude() {
        let env = Env::new(&[]);
        let (p, rx) = env.pipeline();
        p.start_job(
            vod(),
            Some("https://www.twitch.tv/videos/1".into()),
            StartOptions::default(),
        )
        .unwrap();
        let events = until_rest(&rx);
        assert_eq!(phases(&events)[0], Phase::Preparing);
        let log = env.log();
        let prepare = log.find("prepare").expect("prepare ran");
        let clips = log.find("/clips").expect("claude ran");
        assert!(prepare < clips, "{log}");
        assert!(log.contains("--twitch"), "{log}");
        assert_eq!(
            env.claude_calls()[0],
            format!(
                "/clips \"{}\" https://www.twitch.tv/videos/1 --gui --lang fr|",
                vod()
            )
        );
    }

    #[test]
    fn moments_emitted_on_validate_step() {
        let env = Env::new(&[]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        let events = until_rest(&rx);
        let moments = events
            .iter()
            .find_map(|e| match e {
                Event::Moments(m) => Some(m.clone()),
                _ => None,
            })
            .expect("moments event");
        assert_eq!(moments["moments"][0]["hook"], "Ça part en vrille");
        assert!(events.contains(&Event::Step(Step::Validate)));
        assert!(events.contains(&Event::Say(
            "There are 4 moments to validate. Which ones to keep?".into()
        )));
        assert_eq!(last_phase(&events), Phase::Validating);
        assert_eq!(session(&p), Some("sess-1".into()));
    }

    #[test]
    fn render_request_triggers_render_then_resumes_with_result() {
        let turn3 = path_str(&fixtures().join("stream_turn3.jsonl"));
        let turn1 = path_str(&fixtures().join("stream_turn1.jsonl"));
        let env = Env::new(&[
            ("FAKE_FIXTURE", turn3.as_str()),
            ("FAKE_FIXTURE_RESUME", turn1.as_str()),
        ]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        let events = until_rest(&rx);
        let ph = phases(&events);
        let editing = ph.iter().position(|p| *p == Phase::Editing).unwrap();
        let rendering = ph.iter().position(|p| *p == Phase::Rendering).unwrap();
        assert!(editing < rendering, "{ph:?}");
        // The finished clips go to the review screen.
        assert_eq!(last_phase(&events), Phase::Reviewing);
        assert_eq!(done_events(&events), 0, "{events:?}");
        assert!(env.log().contains("--ids"));
        assert!(env.log().contains("1,3"));
        let calls = env.claude_calls();
        assert_eq!(calls.len(), 2, "{calls:?}");
        assert!(calls[1].starts_with("Render done: "), "{}", calls[1]);
        assert!(calls[1].contains("1.mp4") && calls[1].contains("3.mp4"));
        assert!(calls[1].ends_with("|sess-1"), "{}", calls[1]);
        assert_eq!(clips_events(&events).len(), 1, "{events:?}");
        let log = env.log();
        assert!(
            log.rfind("clips").unwrap() > log.find("render").unwrap(),
            "{log}"
        );
    }

    #[test]
    fn render_failure_resumes_with_error_text() {
        let turn3 = path_str(&fixtures().join("stream_turn3.jsonl"));
        let turn1 = path_str(&fixtures().join("stream_turn1.jsonl"));
        let env = Env::new(&[
            ("FAKE_FIXTURE", turn3.as_str()),
            ("FAKE_FIXTURE_RESUME", turn1.as_str()),
            ("FAKE_FACTORY", "render_fail"),
        ]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        let events = until_rest(&rx);
        let calls = env.claude_calls();
        assert_eq!(calls.len(), 2, "{calls:?}");
        assert!(calls[1].starts_with("Render failed: "), "{}", calls[1]);
        assert!(calls[1].contains("subtitles"), "{}", calls[1]);
        assert!(calls[1].contains("already rendered: 1"), "{}", calls[1]);
        // Claude ends that turn without rendering again: the clip already made is kept.
        assert_eq!(last_phase(&events), Phase::Done);
    }

    #[cfg(unix)]
    #[test]
    fn cancel_kills_all_children() {
        for (var, value) in [("FAKE_FACTORY", "sleep"), ("FAKE_CLAUDE", "sleep")] {
            let probe = Env::new(&[]);
            let pid_file = probe.dir.path().join("child.pid");
            let env = Env::new(&[(var, value), ("FAKE_PID_FILE", &path_str(&pid_file))]);
            let (p, rx) = env.pipeline();
            p.start_job(vod(), None, StartOptions::default()).unwrap();
            std::thread::sleep(Duration::from_millis(800));
            p.cancel();
            let events = until_rest(&rx);
            assert_eq!(last_phase(&events), Phase::Idle, "{var}");
            #[cfg(unix)]
            assert!(
                crate::proc::gone(&pid_file),
                "{var}: grandchild still running"
            );
            // Nothing runs any more: a new job may start.
            assert!(p.start_job(vod(), None, StartOptions::default()).is_ok());
            p.cancel();
            until_rest(&rx);
        }
    }

    #[test]
    fn reopen_on_the_moments_starts_a_new_session() {
        let mut env = Env::new(&[]);
        {
            let (p, rx) = env.pipeline();
            p.start_job(vod(), None, StartOptions::default()).unwrap();
            assert_eq!(last_phase(&until_rest(&rx)), Phase::Validating);
        }
        // The app is closed and reopened on the same VOD, which now has moments.
        env.set_clips(r#"{"moments":1,"clips":[]}"#);
        let (p, rx) = choosing(&env);
        p.resume_job(Start::Moments).unwrap();
        let events = until_rest(&rx);
        assert_eq!(last_phase(&events), Phase::Validating);
        assert!(events.iter().any(|e| matches!(e, Event::Moments(_))));
        assert_eq!(
            env.claude_calls().len(),
            1,
            "no claude call before a message"
        );
        assert_eq!(session(&p), None, "no session before a message");
        p.confirm_selection(vec![1, 3]).unwrap();
        until_rest(&rx);
        // The stored session may predate the skill's review step: a new one picks the VOD up.
        assert_eq!(
            env.claude_calls()[1..],
            [
                format!("/clips \"{}\" --gui --lang fr --start moments|", vod()),
                "keep 1, 3|sess-1".to_owned(),
            ]
        );
    }

    #[test]
    fn zero_moments_is_not_a_failure() {
        let probe = tempfile::tempdir().unwrap();
        let empty = probe.path().join("empty.json");
        std::fs::write(&empty, r#"{"vod":"x","offset":null,"moments":[]}"#).unwrap();
        let env = Env::new(&[("FAKE_MOMENTS", &path_str(&empty))]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        let events = until_rest(&rx);
        assert_eq!(last_phase(&events), Phase::Done);
        let message = events
            .iter()
            .find_map(|e| match e {
                Event::Done {
                    ok: true, message, ..
                } => Some(message.clone()),
                _ => None,
            })
            .expect("done event");
        assert!(message.contains("No moment"), "{message}");
    }

    #[test]
    fn vod_path_with_spaces_and_accents_reaches_factory_intact() {
        let env = Env::new(&[]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        until_rest(&rx);
        let log = env.log();
        if cfg!(windows) {
            assert!(log.contains(&vod()), "{log}");
        } else {
            // One argument per line: the path is a single, unchanged argument.
            assert!(log.lines().any(|l| l == vod()), "{log}");
        }
    }

    #[test]
    fn messages_are_sent_on_one_line() {
        assert_eq!(one_line("a\r\nb\n\nc"), "a b c");
    }

    #[test]
    fn selection_message_lists_ids() {
        assert_eq!(selection_message(&[1, 3, 5]), "keep 1, 3, 5");
    }

    #[test]
    fn work_dir_from_prepare_output() {
        let out = "VOD of 5 min.\nWork dir: C:\\x\\work\\été 2026\n";
        assert_eq!(
            parse_work_dir(out),
            Some(PathBuf::from("C:\\x\\work\\été 2026"))
        );
        assert_eq!(parse_work_dir("nothing"), None);
    }

    #[test]
    fn rendered_clips_from_render_output() {
        let out = "clip 1: C:\\clips\\a b.mp4\nother\nclip 12: /x/c.mp4\n";
        assert_eq!(
            parse_clips(out),
            [
                (1, "C:\\clips\\a b.mp4".to_owned()),
                (12, "/x/c.mp4".to_owned())
            ]
        );
    }

    #[test]
    fn config_points_factory_at_the_installed_tools() {
        let data = PathBuf::from("data");
        let tools = Tools {
            uv: data.join("bin/uv.exe"),
            ffmpeg_dir: Some(data.join("tools/ffmpeg/bin")),
            downloader: data.join("tools/twitch_downloader/TwitchDownloaderCLI.exe"),
            project_dir: data.join("project"),
        };
        let cfg = Config::for_tools(&tools, PathBuf::from("claude"), PathBuf::from("clips"));
        assert_eq!(cfg.factory.0, tools.uv);
        assert_eq!(cfg.factory.1, ["run", "python", "-m", "factory"]);
        assert_eq!(cfg.project_dir, tools.project_dir);
        let var = |k: &str| {
            cfg.env
                .iter()
                .find(|(key, _)| key == k)
                .map(|(_, v)| v.clone())
        };
        // `work/` must sit in the project: the skill finds it with Glob `work/*`.
        assert_eq!(var("FACTORY_HOME"), Some(path_str(&tools.project_dir)));
        assert_eq!(var("FACTORY_CLIPS"), Some("clips".into()));
        assert_eq!(var("TWITCH_DOWNLOADER"), Some(path_str(&tools.downloader)));
        assert_eq!(var("UV_NO_SYNC"), Some("1".into()));
        let path: Vec<PathBuf> = std::env::split_paths(&var("PATH").unwrap()).collect();
        assert_eq!(
            path[..2],
            [data.join("bin"), tools.ffmpeg_dir.clone().unwrap()]
        );
    }

    #[test]
    fn app_runs_factory_with_native_tools() {
        let data = PathBuf::from("data");
        let tools = Tools {
            uv: data.join("bin/uv"),
            ffmpeg_dir: None,
            downloader: data.join("tools/twitch_downloader/TwitchDownloaderCLI"),
            project_dir: data.join("project"),
        };
        let cfg = Config::for_tools(&tools, PathBuf::from("claude"), PathBuf::from("clips"));
        let wsl = cfg.env.iter().find(|(k, _)| k == "FACTORY_WSL");
        // Inside WSL too, the Linux app runs Linux tools: factory must not convert paths.
        assert_eq!(
            wsl.map(|(_, v)| v.as_str()),
            if cfg!(unix) { Some("0") } else { None }
        );
    }

    #[test]
    fn system_ffmpeg_adds_no_path_entry() {
        let data = PathBuf::from("data");
        let tools = Tools {
            uv: data.join("bin/uv"),
            ffmpeg_dir: None,
            downloader: data.join("tools/twitch_downloader/TwitchDownloaderCLI"),
            project_dir: data.join("project"),
        };
        let cfg = Config::for_tools(&tools, PathBuf::from("claude"), PathBuf::from("clips"));
        let path = cfg.env.iter().find(|(k, _)| k == "PATH").unwrap().1.clone();
        let path: Vec<PathBuf> = std::env::split_paths(&path).collect();
        let system: Vec<PathBuf> =
            std::env::split_paths(&std::env::var_os("PATH").unwrap_or_default()).collect();
        assert_eq!(path[0], data.join("bin"));
        assert_eq!(path[1..], system[..]);
    }

    fn moments_events(events: &[Event]) -> usize {
        events
            .iter()
            .filter(|e| matches!(e, Event::Moments(_)))
            .count()
    }

    fn failure(events: &[Event]) -> Failure {
        match last_phase(events) {
            Phase::Failed(f) => f,
            other => panic!("not failed: {other:?}"),
        }
    }

    #[test]
    fn chat_turn_in_validation_refreshes_moments() {
        let added = path_str(&fixtures().join("stream_add_moment.jsonl"));
        let env = Env::new(&[("FAKE_FIXTURE_RESUME", added.as_str())]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        assert_eq!(last_phase(&until_rest(&rx)), Phase::Validating);
        p.send_message("il y a un bon moment vers 2:28:20".into())
            .unwrap();
        let events = until_rest(&rx);
        assert_eq!(moments_events(&events), 1, "{events:?}");
        assert_eq!(last_phase(&events), Phase::Validating);
    }

    #[test]
    fn no_moments_shown_before_the_validate_step() {
        // Claude asks "reuse or redo?" about an existing moments.json.
        let turn1 = path_str(&fixtures().join("stream_turn1.jsonl"));
        let env = Env::new(&[("FAKE_FIXTURE", turn1.as_str())]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        let events = until_rest(&rx);
        assert_eq!(moments_events(&events), 0, "{events:?}");
        assert_eq!(last_phase(&events), Phase::Selecting);
    }

    #[test]
    fn turn_without_validate_step_shows_moments_when_the_file_exists() {
        // The skill stopped after writing an empty moments.json: nothing to ask, nothing to type.
        let turn1 = path_str(&fixtures().join("stream_turn1.jsonl"));
        let env = Env::new(&[("FAKE_FIXTURE", turn1.as_str())]);
        std::fs::write(env.work().join("moments.json"), "{}").unwrap();
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        let events = until_rest(&rx);
        assert_eq!(moments_events(&events), 1, "{events:?}");
    }

    #[test]
    fn confirming_the_selection_leaves_validation_at_once() {
        // Announcing "busy" in the Validating phase sent the app back to the validation screen.
        let env = Env::new(&[]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        assert_eq!(last_phase(&until_rest(&rx)), Phase::Validating);
        p.confirm_selection(vec![1, 3]).unwrap();
        let events = until_rest(&rx);
        assert_eq!(
            events[0],
            Event::Phase {
                phase: Phase::Editing,
                busy: true
            },
            "{events:?}"
        );
    }

    #[test]
    fn an_edit_turn_without_render_fails_instead_of_going_back_to_validation() {
        // Claude stopped before rendering (a tool denied): showing the moments again looked
        // as if the validation had been forgotten.
        let stopped = path_str(&fixtures().join("stream_edit_stopped.jsonl"));
        let env = Env::new(&[("FAKE_FIXTURE_RESUME", stopped.as_str())]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        until_rest(&rx);
        p.confirm_selection(vec![1]).unwrap();
        let events = until_rest(&rx);
        assert_eq!(moments_events(&events), 0, "{events:?}");
        let f = failure(&events);
        assert_eq!(f.reason, FailReason::Claude);
        assert_eq!(
            f.detail.as_deref(),
            Some("The edit is stuck: clip-editor could not write the recipes.")
        );
    }

    #[test]
    fn chat_turn_announces_busy_before_it_rests() {
        let env = Env::new(&[]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        until_rest(&rx);
        p.send_message("il y a un bon moment".into()).unwrap();
        let events = until_rest(&rx);
        assert!(
            matches!(events[0], Event::Phase { busy: true, .. }),
            "{events:?}"
        );
    }

    #[test]
    fn crash_on_resume_keeps_the_session() {
        let mut env = Env::new(&[("FAKE_CLAUDE", "fail_on_resume")]);
        env.set_clips(r#"{"moments":1,"clips":[]}"#);
        let (p, rx) = choosing(&env);
        p.resume_job(Start::Moments).unwrap();
        until_rest(&rx);
        p.confirm_selection(vec![1]).unwrap();
        let events = until_rest(&rx);
        assert!(
            matches!(last_phase(&events), Phase::Failed(_)),
            "{events:?}"
        );
        assert_eq!(
            env.claude_calls(),
            [
                format!("/clips \"{}\" --gui --lang fr --start moments|", vod()),
                "keep 1|sess-1".to_owned(),
            ]
        );
        assert_eq!(session(&p), Some("sess-1".into()));
    }

    #[test]
    fn message_starting_with_a_dash_is_not_a_flag() {
        let env = Env::new(&[]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        until_rest(&rx);
        p.send_message("-p move moment 2".into()).unwrap();
        until_rest(&rx);
        let calls = env.claude_calls();
        assert!(calls.last().unwrap().starts_with(" -p"), "{calls:?}");
    }

    #[test]
    fn factory_spawn_sets_factory_lang() {
        let env = Env::new(&[]);
        let (p, rx) = env.pipeline();
        p.set_lang(Lang::En);
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        until_rest(&rx);
        let log = env.log();
        assert!(log.contains("FACTORY_LANG=en"), "{log}");
        assert!(log.contains("CLAUDE_FACTORY_LANG=en"), "{log}");
        assert!(!log.contains("FACTORY_LANG=fr"), "{log}");
    }

    #[test]
    fn prepare_args_carry_range_and_instructions() {
        let opts = StartOptions {
            instructions: Some(
                "-- \"50%\" & co
line 2"
                    .into(),
            ),
            from: Some(3600.0),
            to: None,
        };
        assert_eq!(
            prepare_args("v.mp4", None, &opts),
            [
                "prepare",
                "v.mp4",
                "--from",
                "3600.000",
                "--instructions=-- \"50%\" & co
line 2"
            ]
        );
    }

    #[test]
    fn prepare_args_without_options_are_unchanged() {
        assert_eq!(
            prepare_args(
                "v.mp4",
                Some("https://www.twitch.tv/videos/1"),
                &StartOptions::default()
            ),
            [
                "prepare",
                "v.mp4",
                "--twitch",
                "https://www.twitch.tv/videos/1"
            ]
        );
    }

    #[test]
    fn instructions_and_range_go_to_prepare_not_to_claude() {
        let env = Env::new(&[]);
        let (p, rx) = env.pipeline();
        p.set_lang(Lang::En);
        let opts = StartOptions {
            instructions: Some("funny".into()),
            from: Some(60.0),
            to: Some(120.0),
        };
        p.start_job(vod(), None, opts).unwrap();
        until_rest(&rx);
        // The fake logs one argument per line on Linux and a spaced line on Windows.
        let log = env.log().split_whitespace().collect::<Vec<_>>().join(" ");
        assert!(log.contains("--from 60.000"), "{log}");
        assert!(log.contains("--to 120.000"), "{log}");
        assert!(log.contains("--instructions=funny"), "{log}");
        assert_eq!(
            env.claude_calls(),
            [format!("/clips \"{}\" --gui --lang en|", vod())]
        );
    }

    #[test]
    fn start_prompt_always_passes_the_language() {
        assert_eq!(
            start_prompt("v.mp4", None, Lang::Fr, None),
            "/clips \"v.mp4\" --gui --lang fr"
        );
        assert_eq!(
            start_prompt("v.mp4", None, Lang::En, None),
            "/clips \"v.mp4\" --gui --lang en"
        );
        assert_eq!(
            start_prompt(
                "v.mp4",
                Some("https://www.twitch.tv/videos/1"),
                Lang::Fr,
                None
            ),
            "/clips \"v.mp4\" https://www.twitch.tv/videos/1 --gui --lang fr"
        );
    }

    #[test]
    fn claude_prompt_forwards_lang() {
        let env = Env::new(&[]);
        let (p, rx) = env.pipeline();
        p.set_lang(Lang::En);
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        until_rest(&rx);
        assert_eq!(
            env.claude_calls(),
            [format!("/clips \"{}\" --gui --lang en|", vod())]
        );
    }

    #[test]
    fn dead_session_starts_a_fresh_one() {
        let mut env = Env::new(&[("FAKE_CLAUDE", "dead_once")]);
        env.set_clips(r#"{"moments":1,"clips":[]}"#);
        let (p, rx) = choosing(&env);
        p.resume_job(Start::Moments).unwrap();
        assert_eq!(last_phase(&until_rest(&rx)), Phase::Validating);
        p.confirm_selection(vec![1]).unwrap();
        let events = until_rest(&rx);
        // The new session picks the VOD up at the moments, then gets the selection again.
        let start = format!("/clips \"{}\" --gui --lang fr --start moments|", vod());
        assert_eq!(
            env.claude_calls(),
            [
                start.clone(),
                "keep 1|sess-1".to_owned(),
                start,
                "keep 1|sess-1".to_owned(),
            ]
        );
        assert_eq!(last_phase(&events), Phase::Validating);
        assert_eq!(session(&p), Some("sess-1".into()));
    }

    #[test]
    fn rendered_clips_survive_a_failed_turn() {
        let turn3 = path_str(&fixtures().join("stream_turn3.jsonl"));
        let error = path_str(&fixtures().join("stream_error.jsonl"));
        let env = Env::new(&[
            ("FAKE_FIXTURE", turn3.as_str()),
            ("FAKE_FIXTURE_RESUME", error.as_str()),
        ]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        let events = until_rest(&rx);
        assert_eq!(last_phase(&events), Phase::Done);
        let files = events
            .iter()
            .find_map(|e| match e {
                Event::Done { files, .. } => Some(files.len()),
                _ => None,
            })
            .expect("done event");
        assert_eq!(files, 2);
    }

    #[test]
    fn failed_turn_reports_a_reason() {
        let error = path_str(&fixtures().join("stream_error.jsonl"));
        let env = Env::new(&[("FAKE_FIXTURE", error.as_str())]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        let f = failure(&until_rest(&rx));
        assert_eq!(f.reason, FailReason::Claude);
        assert!(
            f.message.starts_with("Claude Code stopped"),
            "{}",
            f.message
        );
        assert!(f.detail.unwrap().contains("529"));
    }

    #[test]
    fn claude_failures_are_classified() {
        let reason = |text: &str| claude_failure(text.into()).reason;
        assert_eq!(
            reason("Invalid API key · Please run /login"),
            FailReason::Login
        );
        assert_eq!(
            reason("Claude Code stopped (code 1) without an answer.\nOAuth token has expired"),
            FailReason::Login
        );
        assert_eq!(
            reason("You've hit your limit · resets 3pm"),
            FailReason::Quota
        );
        assert_eq!(
            reason("Claude AI usage limit reached|1792811400"),
            FailReason::Quota
        );
        assert_eq!(reason("API Error: 529 overloaded"), FailReason::Claude);
    }

    #[test]
    fn factory_failure_keeps_the_detail_apart() {
        let env = Env::new(&[]);
        let mut cfg = env.cfg.clone();
        cfg.factory.0 = fixtures().join("no_such_factory");
        let (tx, rx) = mpsc::channel();
        let tx = std::sync::Mutex::new(tx);
        let p = Pipeline::new(
            cfg,
            Arc::new(move |e| {
                let _ = tx.lock().unwrap().send(e);
            }),
        );
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        let f = failure(&until_rest(&rx));
        assert_eq!(f.reason, FailReason::Factory);
        assert!(!f.message.contains('\n'), "{}", f.message);
        assert!(f.detail.is_some());
    }

    #[test]
    fn busy_pipeline_refuses_a_second_job() {
        let pid_dir = tempfile::tempdir().unwrap();
        let pid_file = pid_dir.path().join("p.pid");
        let env = Env::new(&[
            ("FAKE_FACTORY", "sleep"),
            ("FAKE_PID_FILE", &path_str(&pid_file)),
        ]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        assert!(p.start_job(vod(), None, StartOptions::default()).is_err());
        assert!(p.send_message("salut".into()).is_err());
        p.cancel();
        until_rest(&rx);
    }

    const ONE_CLIP: &str = r#"{"moments":2,"clips":[{"id":1,"file":"C:/clips/01_a.mp4","title":"A","description":"d","duration":31.5}]}"#;

    fn clips_events(events: &[Event]) -> Vec<Value> {
        events
            .iter()
            .filter_map(|e| match e {
                Event::Clips(v) => Some(v.clone()),
                _ => None,
            })
            .collect()
    }

    fn done_events(events: &[Event]) -> usize {
        events
            .iter()
            .filter(|e| matches!(e, Event::Done { .. }))
            .count()
    }

    /// Starts the job on a VOD with earlier work and waits for the choice.
    fn choosing(env: &Env) -> (Pipeline, Receiver<Event>) {
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        assert_eq!(last_phase(&until_rest(&rx)), Phase::Choosing);
        (p, rx)
    }

    #[test]
    fn reopen_with_clips_offers_the_choice() {
        let mut env = Env::new(&[]);
        env.set_clips(ONE_CLIP);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        let events = until_rest(&rx);
        assert!(
            events.contains(&Event::Resume {
                moments: 2,
                clips: 1
            }),
            "{events:?}"
        );
        assert_eq!(last_phase(&events), Phase::Choosing);
        assert!(env.claude_calls().is_empty(), "{:?}", env.claude_calls());
    }

    #[test]
    fn fresh_vod_skips_the_choice() {
        let mut env = Env::new(&[]);
        env.set_clips(r#"{"moments":0,"clips":[]}"#);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        let events = until_rest(&rx);
        assert!(!events.iter().any(|e| matches!(e, Event::Resume { .. })));
        let calls = env.claude_calls();
        assert_eq!(calls.len(), 1, "{calls:?}");
        assert!(!calls[0].contains("--start"), "{}", calls[0]);
    }

    #[test]
    fn resume_clips_shows_clips_without_claude() {
        let mut env = Env::new(&[]);
        env.set_clips(ONE_CLIP);
        let (p, rx) = choosing(&env);
        p.resume_job(Start::Clips).unwrap();
        let events = until_rest(&rx);
        let clips = clips_events(&events);
        assert_eq!(clips.len(), 1, "{events:?}");
        assert_eq!(clips[0]["clips"][0]["id"], 1);
        assert_eq!(last_phase(&events), Phase::Reviewing);
        assert!(env.claude_calls().is_empty(), "{:?}", env.claude_calls());
    }

    #[test]
    fn resume_new_retires_then_selects() {
        let mut env = Env::new(&[]);
        env.set_clips(ONE_CLIP);
        let (p, rx) = choosing(&env);
        p.resume_job(Start::New).unwrap();
        let events = until_rest(&rx);
        assert!(phases(&events).contains(&Phase::Selecting), "{events:?}");
        let log = env.log();
        let retire = log.find("retire").expect("retire ran");
        let start = log
            .find("--start new")
            .expect("claude ran with --start new");
        assert!(retire < start, "{log}");
        assert_eq!(
            env.claude_calls(),
            [format!("/clips \"{}\" --gui --lang fr --start new|", vod())]
        );
    }

    #[test]
    fn review_round_bootstraps_clips() {
        let turn1 = path_str(&fixtures().join("stream_turn1.jsonl"));
        let mut env = Env::new(&[("FAKE_FIXTURE", turn1.as_str())]);
        env.set_clips(ONE_CLIP);
        let (p, rx) = choosing(&env);
        p.resume_job(Start::Clips).unwrap();
        until_rest(&rx);
        p.send_message("Clip changes: [1] start 3 s earlier.".into())
            .unwrap();
        let events = until_rest(&rx);
        let calls = env.claude_calls();
        assert_eq!(calls.len(), 2, "{calls:?}");
        assert!(calls[0].ends_with("--start clips|"), "{}", calls[0]);
        assert_eq!(calls[1], "Clip changes: [1] start 3 s earlier.|sess-1");
        assert_eq!(last_phase(&events), Phase::Reviewing);
    }

    #[test]
    fn dead_session_in_a_review_round_bootstraps_clips_and_resends() {
        let turn1 = path_str(&fixtures().join("stream_turn1.jsonl"));
        let mut env = Env::new(&[
            ("FAKE_CLAUDE", "dead_once"),
            ("FAKE_FIXTURE", turn1.as_str()),
        ]);
        env.set_clips(ONE_CLIP);
        let (p, rx) = choosing(&env);
        p.resume_job(Start::Clips).unwrap();
        until_rest(&rx);
        p.send_message("Clip changes: [1] a.".into()).unwrap();
        assert_eq!(last_phase(&until_rest(&rx)), Phase::Reviewing);
        p.send_message("Clip changes: [1] b.".into()).unwrap();
        let events = until_rest(&rx);
        let start = format!("/clips \"{}\" --gui --lang fr --start clips|", vod());
        assert_eq!(
            env.claude_calls(),
            [
                start.clone(),
                "Clip changes: [1] a.|sess-1".to_owned(),
                start,
                "Clip changes: [1] a.|sess-1".to_owned(),
                "Clip changes: [1] b.|sess-1".to_owned(),
            ]
        );
        assert_eq!(last_phase(&events), Phase::Reviewing);
        assert_eq!(clips_events(&events).len(), 1, "{events:?}");
    }

    #[test]
    fn render_after_review_round_shows_clips_again() {
        let turn1 = path_str(&fixtures().join("stream_turn1.jsonl"));
        let turn3 = path_str(&fixtures().join("stream_turn3.jsonl"));
        let mut env = Env::new(&[
            ("FAKE_FIXTURE_RESUME_ONCE", turn3.as_str()),
            ("FAKE_FIXTURE_RESUME", turn1.as_str()),
        ]);
        env.set_clips(ONE_CLIP);
        let (p, rx) = choosing(&env);
        p.resume_job(Start::Clips).unwrap();
        until_rest(&rx);
        p.send_message("Clip changes: [1] start 3 s earlier.".into())
            .unwrap();
        let events = until_rest(&rx);
        let log = env.log();
        let render = log.find("render").expect("render ran");
        let clips = log.rfind("clips").unwrap();
        assert!(render < clips, "{log}");
        let calls = env.claude_calls();
        // The first resumed call is the review round (it renders), after the new session's start.
        assert_eq!(calls.len(), 3, "{calls:?}");
        assert!(calls[0].ends_with("--start clips|"), "{calls:?}");
        assert!(calls[2].starts_with("Render done: "), "{calls:?}");
        assert_eq!(clips_events(&events).len(), 1, "{events:?}");
        assert_eq!(done_events(&events), 0, "{events:?}");
        assert_eq!(last_phase(&events), Phase::Reviewing);
    }

    #[test]
    fn turn_without_render_in_review_shows_clips() {
        // A title-only change: Claude edits the recipe and stops without RENDER.
        let stopped = path_str(&fixtures().join("stream_edit_stopped.jsonl"));
        let mut env = Env::new(&[("FAKE_FIXTURE_RESUME", stopped.as_str())]);
        env.set_clips(ONE_CLIP);
        let (p, rx) = choosing(&env);
        p.resume_job(Start::Clips).unwrap();
        until_rest(&rx);
        p.send_message("Clip changes: [1] shorter title.".into())
            .unwrap();
        let events = until_rest(&rx);
        assert_eq!(clips_events(&events).len(), 1, "{events:?}");
        assert_eq!(last_phase(&events), Phase::Reviewing);
    }

    #[test]
    fn keep_after_resume_retires_dropped_clips() {
        let mut env = Env::new(&[]);
        env.set_clips(ONE_CLIP);
        let (p, rx) = choosing(&env);
        p.resume_job(Start::Moments).unwrap();
        assert_eq!(last_phase(&until_rest(&rx)), Phase::Validating);
        p.confirm_selection(vec![2]).unwrap();
        until_rest(&rx);
        let log = env.log();
        let retire = log.find("retire").expect("retire ran");
        let except = log[retire..].find("--except").expect("--except") + retire;
        let keep = log.find("keep 2|").expect("keep sent");
        assert!(retire < except && except < keep, "{log}");
        assert!(log[except..keep].contains('2'), "{log}");
    }

    #[test]
    fn start_prompt_appends_the_start_mode() {
        assert_eq!(
            start_prompt("v.mp4", None, Lang::En, Some(Start::Clips)),
            "/clips \"v.mp4\" --gui --lang en --start clips"
        );
        assert_eq!(
            start_prompt("v.mp4", None, Lang::En, Some(Start::New)),
            "/clips \"v.mp4\" --gui --lang en --start new"
        );
    }

    /// Each `factory` call as `arg arg …`, in order (both fakes' log formats).
    fn factory_calls(env: &Env) -> Vec<String> {
        let mut calls = Vec::new();
        let mut args: Vec<&str> = Vec::new();
        let log = env.log();
        let mut prev = "";
        for line in log.lines() {
            if cfg!(windows) {
                if line.starts_with("FACTORY_LANG=") {
                    calls.push(prev.replace('"', ""));
                }
                prev = line;
            } else if line == "--" {
                calls.push(args.join(" "));
                args.clear();
            } else if !line.contains('|') && !line.contains("FACTORY_LANG=") {
                args.push(line);
            }
        }
        calls
    }

    /// A job reviewing its clips, reopened on a VOD with one clip.
    fn reviewing(env: &mut Env) -> (Pipeline, Receiver<Event>) {
        env.set_clips(ONE_CLIP);
        let (p, rx) = choosing(env);
        p.resume_job(Start::Clips).unwrap();
        assert_eq!(last_phase(&until_rest(&rx)), Phase::Reviewing);
        (p, rx)
    }

    const CARD: &str =
        r#"{"id":1,"file":"x","title":"t","description":"d","duration":42.5,"undo":1}"#;

    #[test]
    fn edit_clip_runs_factory_edit_and_returns_card() {
        let mut env = Env::new(&[]);
        let (p, rx) = reviewing(&mut env);
        let card = p.edit_clip(3, r#"{"trim":[1,2]}"#.into()).unwrap();
        assert_eq!(serde_json::from_str::<Value>(&card).unwrap()["undo"], 1);
        let calls = factory_calls(&env);
        let edit = calls.last().unwrap();
        assert!(edit.starts_with(&format!("edit {} 3 ", vod())), "{calls:?}");
        assert!(edit.contains("trim"), "{edit}");
        assert_eq!(p.clip_words(1).unwrap(), r#"{"cues":[]}"#);
        assert_eq!(
            factory_calls(&env).last().unwrap(),
            &format!("subs {} 1 --json", vod())
        );
        // Outside any job step: no progress line, no phase.
        assert!(rx.try_recv().is_err());
        assert!(p.inner.lock().hand_edited.contains(&3));
        assert_eq!(p.inner.lock().manual, 0);
    }

    #[test]
    fn edit_clip_failure_returns_the_factory_message() {
        let mut env = Env::new(&[("FAKE_FACTORY", "edit_fail")]);
        let (p, _rx) = reviewing(&mut env);
        let err = p.edit_clip(3, "{}".into()).unwrap_err();
        assert!(err.contains("the trim leaves nothing"), "{err}");
        assert!(p.inner.lock().hand_edited.is_empty());
        assert_eq!(p.inner.lock().manual, 0);
    }

    #[test]
    fn trim_moment_runs_factory_trim_moment_and_returns_the_moment() {
        let mut env = Env::new(&[]);
        let (p, _rx) = reviewing(&mut env);
        let moment = p.trim_moment(1, -0.5, 0.5).unwrap();
        assert_eq!(serde_json::from_str::<Value>(&moment).unwrap()["id"], 1);
        assert_eq!(
            factory_calls(&env).last().unwrap(),
            &format!("trim-moment {} 1 --start -0.5 --end 0.5", vod())
        );
        assert!(p.inner.lock().hand_edited.contains(&1));
        assert_eq!(p.inner.lock().manual, 0);
    }

    #[test]
    fn undo_clip_runs_history_undo() {
        let mut env = Env::new(&[]);
        let (p, _rx) = reviewing(&mut env);
        assert_eq!(p.undo_clip(2).unwrap(), CARD);
        assert_eq!(
            factory_calls(&env).last().unwrap(),
            &format!("history undo {} 2", vod())
        );
        assert!(p.inner.lock().hand_edited.contains(&2));
    }

    #[test]
    fn edit_clip_refused_while_busy() {
        let pid_dir = tempfile::tempdir().unwrap();
        let pid_file = pid_dir.path().join("p.pid");
        let env = Env::new(&[
            ("FAKE_FACTORY", "sleep"),
            ("FAKE_PID_FILE", &path_str(&pid_file)),
        ]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        assert_eq!(p.edit_clip(1, "{}".into()).unwrap_err(), busy());
        assert_eq!(p.undo_clip(1).unwrap_err(), busy());
        assert_eq!(p.trim_moment(1, 0.0, 0.1).unwrap_err(), busy());
        assert_eq!(p.clip_words(1).unwrap_err(), busy());
        assert_eq!(p.finish_review().unwrap_err(), busy());
        p.cancel();
        until_rest(&rx);
    }

    #[test]
    fn send_refused_while_manual_render_runs() {
        let mut env = Env::new(&[("FAKE_FACTORY", "edit_slow")]);
        let (p, _rx) = reviewing(&mut env);
        std::thread::scope(|s| {
            let edit = s.spawn(|| p.edit_clip(1, "{}".into()));
            let deadline = std::time::Instant::now() + Duration::from_secs(5);
            while p.inner.lock().manual == 0 {
                assert!(
                    std::time::Instant::now() < deadline,
                    "the edit never started"
                );
                std::thread::sleep(Duration::from_millis(10));
            }
            assert_eq!(p.send_message("x".into()).unwrap_err(), rendering());
            assert!(edit.join().unwrap().is_ok());
        });
        assert_eq!(p.inner.lock().manual, 0);
    }

    #[test]
    fn send_not_refused_while_the_words_load() {
        let turn1 = path_str(&fixtures().join("stream_turn1.jsonl"));
        let mut env = Env::new(&[
            ("FAKE_FACTORY", "subs_slow"),
            ("FAKE_FIXTURE", turn1.as_str()),
        ]);
        let (p, rx) = reviewing(&mut env);
        std::thread::scope(|s| {
            let words = s.spawn(|| p.clip_words(1));
            let deadline = std::time::Instant::now() + Duration::from_secs(5);
            while !factory_calls(&env).iter().any(|c| c.starts_with("subs")) {
                assert!(
                    std::time::Instant::now() < deadline,
                    "the words never started"
                );
                std::thread::sleep(Duration::from_millis(10));
            }
            p.send_message("Clip changes: [1] a.".into()).unwrap();
            assert!(words.join().unwrap().is_ok());
        });
        until_rest(&rx);
    }

    #[test]
    fn failed_snapshot_warns_and_the_round_still_runs() {
        let turn1 = path_str(&fixtures().join("stream_turn1.jsonl"));
        let mut env = Env::new(&[
            ("FAKE_FACTORY", "snapshot_fail"),
            ("FAKE_FIXTURE", turn1.as_str()),
        ]);
        let (p, rx) = reviewing(&mut env);
        p.send_message("Clip changes: [1] a.".into()).unwrap();
        let events = until_rest(&rx);
        assert!(
            events
                .iter()
                .any(|e| matches!(e, Event::Warning(w) if w.contains("clip 2: no recipe"))),
            "{events:?}"
        );
        assert!(env.claude_calls().len() >= 2);
    }

    #[test]
    fn hand_trimmed_moments_are_named_in_the_validation_round() {
        let turn1 = path_str(&fixtures().join("stream_turn1.jsonl"));
        let mut env = Env::new(&[("FAKE_FIXTURE", turn1.as_str())]);
        let (p, rx) = reviewing(&mut env);
        p.inner.lock().job.as_mut().unwrap().clips_shown = false;
        p.trim_moment(2, 0.0, 0.5).unwrap();
        p.send_message("Changes: [1] a. Keeping for now: 1.".into())
            .unwrap();
        until_rest(&rx);
        assert_eq!(
            env.claude_calls().last().unwrap(),
            "Changes: [1] a. Keeping for now: 1. Edited by hand since the last round: 2.|sess-1"
        );
        assert!(p.inner.lock().hand_edited.is_empty());
    }

    #[test]
    fn review_round_snapshots_and_prunes_and_lists_hand_edits() {
        let turn1 = path_str(&fixtures().join("stream_turn1.jsonl"));
        let mut env = Env::new(&[("FAKE_FIXTURE", turn1.as_str())]);
        let (p, rx) = reviewing(&mut env);
        p.edit_clip(3, "{}".into()).unwrap();
        p.send_message("Clip changes: [1] a.".into()).unwrap();
        assert_eq!(last_phase(&until_rest(&rx)), Phase::Reviewing);
        let calls = env.claude_calls();
        assert_eq!(
            calls[1],
            "Clip changes: [1] a. Edited by hand since the last round: 3.|sess-1"
        );
        let log = env.log();
        let round = log.find("Clip changes: [1] a.").unwrap();
        let snapshot = log.find("snapshot").expect("snapshot ran");
        let prune = log.find("prune").expect("prune ran");
        assert!(snapshot < round && round < prune, "{log}");
        let factory = factory_calls(&env);
        assert!(
            factory.contains(&format!("history snapshot {}", vod())),
            "{factory:?}"
        );
        assert!(
            factory.contains(&format!("history prune {}", vod())),
            "{factory:?}"
        );
        p.send_message("Clip changes: [1] b.".into()).unwrap();
        until_rest(&rx);
        assert_eq!(env.claude_calls()[2], "Clip changes: [1] b.|sess-1");
        let log = env.log();
        assert!(log.rfind("snapshot").unwrap() > round, "{log}");
    }

    #[test]
    fn review_round_prunes_before_showing_the_clips() {
        // The cards' undo counts come from `factory clips`: they must not count the entries prune drops.
        let turn1 = path_str(&fixtures().join("stream_turn1.jsonl"));
        let mut env = Env::new(&[("FAKE_FIXTURE", turn1.as_str())]);
        let (p, rx) = reviewing(&mut env);
        let shown_before = factory_calls(&env).len();
        p.send_message("Clip changes: [1] a.".into()).unwrap();
        assert_eq!(last_phase(&until_rest(&rx)), Phase::Reviewing);
        let calls = factory_calls(&env)[shown_before..].to_vec();
        let prune = calls
            .iter()
            .position(|c| *c == format!("history prune {}", vod()))
            .unwrap_or_else(|| panic!("{calls:?}"));
        let clips = calls
            .iter()
            .rposition(|c| *c == format!("clips {}", vod()))
            .unwrap_or_else(|| panic!("{calls:?}"));
        assert!(prune < clips, "{calls:?}");
    }

    #[test]
    fn start_job_finishes_leftover_history() {
        let env = Env::new(&[]);
        let (p, rx) = env.pipeline();
        p.start_job(vod(), None, StartOptions::default()).unwrap();
        until_rest(&rx);
        let calls = factory_calls(&env);
        let prepare = calls.iter().position(|c| c.starts_with("prepare")).unwrap();
        let finish = calls
            .iter()
            .position(|c| *c == format!("history finish {}", vod()))
            .unwrap_or_else(|| panic!("{calls:?}"));
        assert!(prepare < finish, "{calls:?}");
        // A job on another VOD finishes the first one's history before preparing.
        let other = format!("{}2.mp4", vod());
        p.start_job(other.clone(), None, StartOptions::default())
            .unwrap();
        until_rest(&rx);
        let calls = factory_calls(&env);
        let first = calls
            .iter()
            .rposition(|c| *c == format!("history finish {}", vod()))
            .unwrap();
        let prepare = calls
            .iter()
            .position(|c| *c == format!("prepare {other}"))
            .unwrap();
        assert!(finish < first && first < prepare, "{calls:?}");
    }

    #[test]
    fn finish_review_runs_history_finish() {
        let mut env = Env::new(&[]);
        let (p, _rx) = reviewing(&mut env);
        p.finish_review().unwrap();
        assert_eq!(
            factory_calls(&env).last().unwrap(),
            &format!("history finish {}", vod())
        );
    }

    #[test]
    fn manual_commands_need_a_job() {
        let env = Env::new(&[]);
        let (p, _rx) = env.pipeline();
        assert_eq!(p.finish_review().unwrap_err(), no_conversation());
    }
}
