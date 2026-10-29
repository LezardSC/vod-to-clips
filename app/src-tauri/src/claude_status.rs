//! Is Claude Code installed, and is the user logged in?

use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use serde::Serialize;
use serde_json::Value;

use crate::proc;

#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(tag = "kind")]
pub enum ClaudeStatus {
    Missing,
    NotLoggedIn,
    Ready {
        auth_method: String,
        subscription: Option<String>,
    },
}

/// Names `claude` can have in a folder: the native installer's `.exe`, then npm's shim.
const NAMES: &[&str] = if cfg!(windows) {
    &["claude.exe", "claude.cmd"]
} else {
    &["claude"]
};

/// Finds `claude` on PATH, then in the native installer's `~/.local/bin` and, on Windows,
/// npm's global folder. The app's own PATH is frozen at launch, so a Claude Code installed
/// while the app runs is only found through the fixed folders.
pub fn find_claude() -> Option<PathBuf> {
    let home = std::env::var_os(if cfg!(windows) { "USERPROFILE" } else { "HOME" });
    let mut dirs: Vec<PathBuf> = std::env::var_os("PATH")
        .map(|p| std::env::split_paths(&p).collect())
        .unwrap_or_default();
    if cfg!(windows)
        && let Some(appdata) = std::env::var_os("APPDATA")
    {
        dirs.push(PathBuf::from(appdata).join("npm"));
    }
    find_in(std::env::join_paths(dirs).ok(), home.map(PathBuf::from))
}

pub fn find_in(path: Option<OsString>, home: Option<PathBuf>) -> Option<PathBuf> {
    let dirs = path.iter().flat_map(std::env::split_paths);
    let native = home.map(|h| h.join(".local").join("bin"));
    dirs.chain(native)
        .flat_map(|dir| NAMES.iter().map(move |name| dir.join(name)))
        .find(|candidate| candidate.is_file())
}

/// `claude --version` must succeed, then `claude auth status --json` tells the login state
/// (it exits non-zero when logged out, so only its output counts).
pub fn check(claude_bin: &Path) -> ClaudeStatus {
    let version = proc::hidden(claude_bin)
        .arg("--version")
        .stdin(Stdio::null())
        .output();
    if !version.is_ok_and(|out| out.status.success()) {
        return ClaudeStatus::Missing;
    }
    match proc::hidden(claude_bin)
        .args(["auth", "status", "--json"])
        .stdin(Stdio::null())
        .output()
    {
        Ok(out) => parse_auth_status(&String::from_utf8_lossy(&out.stdout)),
        Err(_) => ClaudeStatus::Missing,
    }
}

pub fn parse_auth_status(json: &str) -> ClaudeStatus {
    let Ok(v) = serde_json::from_str::<Value>(json) else {
        return ClaudeStatus::NotLoggedIn;
    };
    if v["loggedIn"] != true {
        return ClaudeStatus::NotLoggedIn;
    }
    ClaudeStatus::Ready {
        auth_method: v["authMethod"].as_str().unwrap_or_default().to_owned(),
        subscription: v["subscriptionType"].as_str().map(str::to_owned),
    }
}

/// Login is interactive: the UI runs this in a visible console. On Linux the app has no
/// console, so it goes through Debian/Ubuntu's `x-terminal-emulator` alternative.
pub fn login_command(claude_bin: &Path) -> (PathBuf, Vec<String>) {
    let login = ["auth".to_owned(), "login".to_owned()];
    if cfg!(windows) {
        (claude_bin.to_path_buf(), login.to_vec())
    } else {
        let mut args = vec!["-e".to_owned(), claude_bin.to_string_lossy().into_owned()];
        args.extend(login);
        (PathBuf::from("x-terminal-emulator"), args)
    }
}

/// Opens `claude auth login` in its own console or terminal window, without waiting for it.
pub fn open_login(claude_bin: &Path) -> std::io::Result<()> {
    let (bin, args) = login_command(claude_bin);
    let mut cmd = Command::new(bin);
    cmd.args(args);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NEW_CONSOLE: u32 = 0x0000_0010;
        cmd.creation_flags(CREATE_NEW_CONSOLE);
    }
    cmd.spawn().map(|_| ())
}

#[cfg(test)]
mod tests {
    use super::*;

    const EXE: &str = if cfg!(windows) {
        "claude.exe"
    } else {
        "claude"
    };

    #[test]
    fn parse_logged_in() {
        let json = r#"{"loggedIn": true, "authMethod": "claude.ai", "apiProvider": "firstParty", "subscriptionType": "pro"}"#;
        assert_eq!(
            parse_auth_status(json),
            ClaudeStatus::Ready {
                auth_method: "claude.ai".into(),
                subscription: Some("pro".into())
            }
        );
    }

    #[test]
    fn parse_logged_in_without_details() {
        assert_eq!(
            parse_auth_status(r#"{"loggedIn": true}"#),
            ClaudeStatus::Ready {
                auth_method: String::new(),
                subscription: None
            }
        );
    }

    #[test]
    fn parse_logged_out() {
        assert_eq!(
            parse_auth_status(r#"{"loggedIn": false}"#),
            ClaudeStatus::NotLoggedIn
        );
    }

    #[test]
    fn parse_garbage_is_not_logged_in() {
        for text in ["", "Not logged in", "{", r#"{"loggedIn": "yes"}"#, "[true]"] {
            assert_eq!(
                parse_auth_status(text),
                ClaudeStatus::NotLoggedIn,
                "{text:?}"
            );
        }
    }

    #[cfg(unix)]
    #[test]
    fn login_runs_in_a_terminal() {
        assert_eq!(
            login_command(Path::new("/x/claude")),
            (
                PathBuf::from("x-terminal-emulator"),
                ["-e", "/x/claude", "auth", "login"]
                    .map(String::from)
                    .to_vec()
            )
        );
    }

    #[test]
    fn missing_binary_is_missing() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(check(&dir.path().join(EXE)), ClaudeStatus::Missing);
    }

    #[cfg(unix)]
    #[test]
    fn check_runs_version_then_auth_status() {
        use std::os::unix::fs::PermissionsExt;
        let dir = tempfile::tempdir().unwrap();
        let bin = dir.path().join("claude");
        let script = |body: &str| {
            std::fs::write(&bin, format!("#!/bin/sh\n{body}\n")).unwrap();
            std::fs::set_permissions(&bin, std::fs::Permissions::from_mode(0o755)).unwrap();
        };
        // Logged out: claude exits 1 but still prints the JSON.
        script(
            r#"[ "$1" = "--version" ] && { echo "2.1.309 (Claude Code)"; exit 0; }
[ "$*" = "auth status --json" ] && { echo '{"loggedIn": false}'; exit 1; }
exit 2"#,
        );
        assert_eq!(check(&bin), ClaudeStatus::NotLoggedIn);
        script(
            r#"[ "$1" = "--version" ] && exit 0
[ "$*" = "auth status --json" ] && { echo '{"loggedIn": true, "authMethod": "claude.ai"}'; exit 0; }
exit 2"#,
        );
        assert!(matches!(check(&bin), ClaudeStatus::Ready { .. }));
        // A `claude` that does not answer `--version` is not Claude Code.
        script("exit 1");
        assert_eq!(check(&bin), ClaudeStatus::Missing);
    }

    #[test]
    fn find_in_path_then_native_install_dir() {
        let home = tempfile::tempdir().unwrap();
        let on_path = tempfile::tempdir().unwrap();
        let native = home.path().join(".local/bin");
        std::fs::create_dir_all(&native).unwrap();
        assert_eq!(find_in(None, Some(home.path().into())), None);

        std::fs::write(native.join(EXE), "").unwrap();
        assert_eq!(
            find_in(None, Some(home.path().into())),
            Some(native.join(EXE))
        );

        std::fs::write(on_path.path().join(EXE), "").unwrap();
        let path = std::env::join_paths([on_path.path()]).unwrap();
        assert_eq!(
            find_in(Some(path), Some(home.path().into())),
            Some(on_path.path().join(EXE))
        );
    }

    #[cfg(windows)]
    #[test]
    fn find_in_accepts_the_npm_shim() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join("claude.cmd"), "").unwrap();
        let path = std::env::join_paths([dir.path()]).unwrap();
        assert_eq!(
            find_in(Some(path), None),
            Some(dir.path().join("claude.cmd"))
        );
    }

    /// Asks the real `claude` of this machine: `cargo test -- --ignored`.
    #[test]
    #[ignore]
    fn real_claude_is_found_and_ready() {
        let bin = find_claude().expect("claude on PATH or in ~/.local/bin");
        assert!(
            matches!(check(&bin), ClaudeStatus::Ready { .. }),
            "{:?}",
            check(&bin)
        );
    }

    #[cfg(windows)]
    #[test]
    fn login_command_is_auth_login() {
        let bin = PathBuf::from("claude");
        assert_eq!(
            login_command(&bin),
            (bin.clone(), vec!["auth".into(), "login".into()])
        );
    }
}
