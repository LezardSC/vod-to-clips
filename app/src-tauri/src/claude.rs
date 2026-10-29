//! Runs the user's `claude` headless and streams its events.

use std::io::{BufRead, BufReader, Read};
use std::path::PathBuf;
use std::process::Stdio;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, Receiver, Sender};
use std::thread;

use crate::lang::tr;
use crate::proc;
use crate::stream::{UiEvent, parse_line};
use crate::tr_fmt;

/// Tools the `/clips --gui` session may use without asking.
const ALLOWED_TOOLS: [&str; 8] = [
    "Bash(uv run python -m factory:*)",
    // Claude Code falls back to PowerShell on Windows without Git for Windows.
    "PowerShell(uv run python -m factory:*)",
    "Read",
    "Write",
    "Edit",
    "Glob",
    "Agent",
    "Skill",
];

/// How much of claude's stderr ends up in an error message.
const STDERR_TAIL: usize = 1500;

pub struct RunConfig {
    pub claude_bin: PathBuf,
    /// Working directory: holds the bundled `.claude/` and `factory/`.
    pub project_dir: PathBuf,
    /// Folders outside `project_dir` claude may touch (VOD folder, clips folder).
    pub extra_dirs: Vec<PathBuf>,
    pub env: Vec<(String, String)>,
}

#[derive(Debug)]
pub enum RunError {
    Spawn(std::io::Error),
}

impl std::fmt::Display for RunError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            RunError::Spawn(e) => write!(
                f,
                "{}",
                tr_fmt!(
                    "Impossible de lancer Claude Code : {e}",
                    "Cannot start Claude Code: {e}"
                )
            ),
        }
    }
}

impl std::error::Error for RunError {}

/// The prompt comes right after `-p` so the variadic `--allowedTools` cannot swallow it.
pub fn build_args(prompt: &str, resume: Option<&str>, extra_dirs: &[PathBuf]) -> Vec<String> {
    let mut args: Vec<String> = ["-p", prompt, "--output-format", "stream-json", "--verbose"]
        .into_iter()
        .chain(["--permission-mode", "acceptEdits", "--allowedTools"])
        .chain(ALLOWED_TOOLS)
        .map(String::from)
        .collect();
    if let Some(id) = resume {
        args.extend(["-r".to_owned(), id.to_owned()]);
    }
    for dir in extra_dirs {
        args.extend(["--add-dir".to_owned(), dir.to_string_lossy().into_owned()]);
    }
    args
}

/// A running `claude`. Dropping it kills claude and its descendants.
pub struct Run {
    tree: proc::Tree,
    cancelled: Arc<AtomicBool>,
    done: Arc<AtomicBool>,
}

/// Starts `claude` with stdin closed (an open empty stdin makes it wait 3 s).
///
/// Events are forwarded as they come, except `RenderRequest` and `Finished`: one process
/// can print several `result` lines (background tasks), so only the last one's are sent,
/// once the process has exited. The receiver always ends with exactly one `Finished`.
pub fn start(
    cfg: &RunConfig,
    prompt: &str,
    resume: Option<&str>,
) -> Result<(Run, Receiver<UiEvent>), RunError> {
    let mut cmd = proc::hidden(&cfg.claude_bin);
    cmd.args(build_args(prompt, resume, &cfg.extra_dirs))
        .current_dir(&cfg.project_dir)
        .env("PYTHONUTF8", "1")
        .envs(cfg.env.iter().map(|(k, v)| (k, v)))
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    let (mut child, tree) = proc::spawn_tree(&mut cmd).map_err(RunError::Spawn)?;

    let stdout = child.stdout.take().expect("piped stdout");
    let mut stderr = child.stderr.take().expect("piped stderr");
    let stderr_reader = thread::spawn(move || {
        let mut buf = Vec::new();
        let _ = stderr.read_to_end(&mut buf);
        let tail = &buf[buf.len().saturating_sub(STDERR_TAIL)..];
        String::from_utf8_lossy(tail).trim().to_owned()
    });

    let (tx, rx) = mpsc::channel();
    let cancelled = Arc::new(AtomicBool::new(false));
    let done = Arc::new(AtomicBool::new(false));
    let run = Run {
        tree,
        cancelled: cancelled.clone(),
        done: done.clone(),
    };

    thread::spawn(move || {
        let last_result = forward(BufReader::new(stdout), &tx);
        let status = child.wait();
        let stderr = stderr_reader.join().unwrap_or_default();
        let ending = if cancelled.load(Ordering::SeqCst) {
            vec![UiEvent::Finished {
                ok: false,
                error: Some(tr("Annulé.", "Cancelled.").into()),
            }]
        } else if !last_result.is_empty() {
            last_result
        } else {
            let code = match status.ok().and_then(|s| s.code()) {
                Some(code) => format!("code {code}"),
                None => tr("interrompu", "interrupted").to_owned(),
            };
            let mut error = tr_fmt!(
                "Claude Code s'est arrêté ({code}) sans réponse.",
                "Claude Code stopped ({code}) without an answer."
            );
            if !stderr.is_empty() {
                error = format!("{error}\n{stderr}");
            }
            vec![UiEvent::Finished {
                ok: false,
                error: Some(error),
            }]
        };
        done.store(true, Ordering::SeqCst);
        for event in ending {
            let _ = tx.send(event);
        }
    });

    Ok((run, rx))
}

/// Sends every event but those of `result` lines, and returns the last result's events.
fn forward(stdout: impl BufRead, tx: &Sender<UiEvent>) -> Vec<UiEvent> {
    let mut last_result = Vec::new();
    for line in stdout.split(b'\n') {
        let Ok(line) = line else { break };
        let events = parse_line(&String::from_utf8_lossy(&line));
        if events.iter().any(|e| matches!(e, UiEvent::Finished { .. })) {
            last_result = events;
        } else {
            for event in events {
                let _ = tx.send(event);
            }
        }
    }
    last_result
}

impl Run {
    /// Kills claude and every process it started. The receiver then gets
    /// `Finished { ok: false, error: "Cancelled." }`.
    pub fn cancel(&mut self) {
        if self.done.load(Ordering::SeqCst) {
            return;
        }
        self.cancelled.store(true, Ordering::SeqCst);
        self.tree.kill();
    }
}

impl Drop for Run {
    fn drop(&mut self) {
        self.cancel();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::stream::Step;
    use std::path::Path;
    use std::time::Duration;

    const TOOLS: [&str; 8] = [
        "Bash(uv run python -m factory:*)",
        "PowerShell(uv run python -m factory:*)",
        "Read",
        "Write",
        "Edit",
        "Glob",
        "Agent",
        "Skill",
    ];

    fn fixtures() -> PathBuf {
        Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures")
    }

    fn fake(env: &[(&str, &str)]) -> RunConfig {
        let bin = if cfg!(windows) {
            "fake_claude.cmd"
        } else {
            "fake_claude.sh"
        };
        RunConfig {
            claude_bin: fixtures().join(bin),
            project_dir: fixtures(),
            extra_dirs: Vec::new(),
            env: env
                .iter()
                .map(|(k, v)| (k.to_string(), v.to_string()))
                .collect(),
        }
    }

    fn collect(rx: Receiver<UiEvent>) -> Vec<UiEvent> {
        let mut events = Vec::new();
        while let Ok(e) = rx.recv_timeout(Duration::from_secs(10)) {
            let last = matches!(e, UiEvent::Finished { .. });
            events.push(e);
            if last {
                break;
            }
        }
        events
    }

    #[test]
    fn args_for_new_session() {
        let mut expected = vec!["-p", "/clips a.mp4 --gui", "--output-format", "stream-json"];
        expected.extend([
            "--verbose",
            "--permission-mode",
            "acceptEdits",
            "--allowedTools",
        ]);
        expected.extend(TOOLS);
        expected.extend(["--add-dir", "D:/vods", "--add-dir", "D:/clips"]);
        let dirs = [PathBuf::from("D:/vods"), PathBuf::from("D:/clips")];
        assert_eq!(build_args("/clips a.mp4 --gui", None, &dirs), expected);
    }

    #[test]
    fn args_for_resume_include_r_flag() {
        let args = build_args("keep 1", Some("sess-1"), &[]);
        assert_eq!(&args[..2], ["-p", "keep 1"]);
        let r = args.iter().position(|a| a == "-r").expect("-r flag");
        assert_eq!(args[r + 1], "sess-1");
        assert!(!args.iter().any(|a| a == "--add-dir"));
    }

    #[test]
    fn args_quote_nothing_for_paths_with_spaces_and_accents() {
        let prompt = r"/clips D:\Mes VODs\été.mp4 --gui";
        let dirs = [PathBuf::from(r"D:\Mes VODs")];
        let args = build_args(prompt, None, &dirs);
        assert_eq!(args[1], prompt);
        assert_eq!(args.last().unwrap(), r"D:\Mes VODs");
    }

    #[test]
    fn runner_forwards_fixture_events_in_order() {
        let fixture = fixtures().join("stream_turn2.jsonl");
        let cfg = fake(&[("FAKE_FIXTURE", fixture.to_str().unwrap())]);
        let (_run, rx) = start(&cfg, "keep 1", Some("sess-1")).unwrap();
        let events = collect(rx);
        assert_eq!(
            events,
            [
                UiEvent::Session("sess-1".into()),
                UiEvent::Step(Step::Layouts),
                UiEvent::Step(Step::Layouts),
                UiEvent::Say(
                    "The layout-checker is running, I'll tell you more as soon as it's done."
                        .into()
                ),
                UiEvent::Session("sess-1".into()),
                UiEvent::Step(Step::Validate),
                UiEvent::Say("There are 4 moments to validate. Which ones to keep?".into()),
                UiEvent::Finished {
                    ok: true,
                    error: None
                },
            ]
        );
    }

    #[test]
    fn render_request_comes_with_the_last_result() {
        let fixture = fixtures().join("stream_turn3.jsonl");
        let cfg = fake(&[("FAKE_FIXTURE", fixture.to_str().unwrap())]);
        let (_run, rx) = start(&cfg, "keep 1, 3", Some("sess-1")).unwrap();
        let events = collect(rx);
        assert_eq!(
            &events[events.len() - 2..],
            [
                UiEvent::RenderRequest(vec![1, 3]),
                UiEvent::Finished {
                    ok: true,
                    error: None
                }
            ]
        );
    }

    #[test]
    fn nonzero_exit_without_result_yields_finished_not_ok() {
        let (_run, rx) = start(&fake(&[("FAKE_CLAUDE", "fail")]), "x", None).unwrap();
        match collect(rx).as_slice() {
            [
                UiEvent::Finished {
                    ok: false,
                    error: Some(error),
                },
            ] => {
                assert!(error.contains("code 3"), "{error}");
                assert!(error.contains("boom"), "{error}");
            }
            other => panic!("{other:?}"),
        }
    }

    #[test]
    fn missing_binary_is_a_spawn_error() {
        let mut cfg = fake(&[]);
        cfg.claude_bin = fixtures().join("no_such_claude");
        assert!(matches!(start(&cfg, "x", None), Err(RunError::Spawn(_))));
    }

    #[test]
    fn cancel_kills_child() {
        let pid_file = std::env::temp_dir().join(format!("fake_claude_{}.pid", std::process::id()));
        let cfg = fake(&[
            ("FAKE_CLAUDE", "sleep"),
            ("FAKE_PID_FILE", pid_file.to_str().unwrap()),
        ]);
        let (mut run, rx) = start(&cfg, "x", None).unwrap();
        std::thread::sleep(Duration::from_millis(500));
        run.cancel();
        // The grandchild holds stdout: the stream only ends once the whole tree is gone.
        assert_eq!(
            collect(rx),
            [UiEvent::Finished {
                ok: false,
                error: Some("Cancelled.".into())
            }]
        );
        #[cfg(unix)]
        {
            let pid = std::fs::read_to_string(&pid_file).unwrap();
            let alive = std::process::Command::new("kill")
                .args(["-0", pid.trim()])
                .status()
                .unwrap()
                .success();
            assert!(!alive, "grandchild {pid} still running");
        }
        let _ = std::fs::remove_file(pid_file);
    }
}
