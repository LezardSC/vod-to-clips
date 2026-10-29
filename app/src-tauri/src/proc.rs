//! Child processes started from the GUI.

use std::ffi::OsStr;
use std::process::{Child, Command};

/// A `Command` that opens no console window on Windows.
pub fn hidden(program: impl AsRef<OsStr>) -> Command {
    #[allow(unused_mut)]
    let mut cmd = Command::new(program);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd
}

/// Handle on a child and every process it starts.
pub struct Tree {
    #[cfg(unix)]
    pid: u32,
    #[cfg(windows)]
    job: win::Job,
}

/// Process groups of the live `Tree`s. Unix has no job object that dies with the app, so
/// `kill_all` ends them when the app exits.
#[cfg(unix)]
static LIVE: std::sync::Mutex<Vec<u32>> = std::sync::Mutex::new(Vec::new());

#[cfg(unix)]
fn live_pids() -> Vec<u32> {
    LIVE.lock().unwrap_or_else(|e| e.into_inner()).clone()
}

#[cfg(unix)]
fn kill_groups(pids: &[u32]) {
    for pid in pids {
        let _ = Command::new("kill")
            .args(["-KILL", "--", &format!("-{pid}")])
            .stderr(std::process::Stdio::null())
            .status();
    }
}

/// Kills every live tree. Called when the app exits: on Windows the job objects already
/// do it, on unix claude, ffmpeg or uv would otherwise keep running headless.
pub fn kill_all() {
    #[cfg(unix)]
    kill_groups(&live_pids());
}

/// Spawns `cmd` so its whole process tree can be killed: on unix the child leads its own
/// process group (killed by `kill_all` when the app exits); on Windows it runs in a job
/// object, which also kills the tree when the `Tree` is dropped (or the app dies).
pub fn spawn_tree(cmd: &mut Command) -> std::io::Result<(Child, Tree)> {
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }
    #[allow(unused_mut)]
    let mut child = cmd.spawn()?;
    #[cfg(windows)]
    {
        match win::Job::new().and_then(|job| job.assign(&child).map(|_| job)) {
            Ok(job) => Ok((child, Tree { job })),
            Err(e) => {
                let _ = child.kill();
                let _ = child.wait();
                Err(e)
            }
        }
    }
    #[cfg(unix)]
    {
        let pid = child.id();
        LIVE.lock().unwrap_or_else(|e| e.into_inner()).push(pid);
        Ok((child, Tree { pid }))
    }
}

#[cfg(unix)]
impl Drop for Tree {
    fn drop(&mut self) {
        LIVE.lock()
            .unwrap_or_else(|e| e.into_inner())
            .retain(|&pid| pid != self.pid);
    }
}

impl Tree {
    /// Kills the child and its descendants. Only call it while the child has not been
    /// reaped: on unix a reaped pid may be reused.
    pub fn kill(&self) {
        #[cfg(windows)]
        self.job.terminate();
        #[cfg(unix)]
        kill_groups(&[self.pid]);
    }
}

#[cfg(windows)]
mod win {
    //! A job object that kills every process in it when terminated or closed.

    use std::os::windows::io::AsRawHandle;
    use std::process::Child;

    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JobObjectExtendedLimitInformation,
        SetInformationJobObject, TerminateJobObject,
    };

    pub struct Job(HANDLE);

    // The handle is only used through the Win32 job API, which is thread-safe.
    unsafe impl Send for Job {}

    impl Job {
        pub fn new() -> std::io::Result<Job> {
            // SAFETY: plain Win32 calls; the handle is owned by `Job` and closed on drop.
            unsafe {
                let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
                if handle.is_null() {
                    return Err(std::io::Error::last_os_error());
                }
                let job = Job(handle);
                let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
                info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                let ok = SetInformationJobObject(
                    job.0,
                    JobObjectExtendedLimitInformation,
                    &info as *const _ as *const _,
                    std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                );
                if ok == 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(job)
            }
        }

        pub fn assign(&self, child: &Child) -> std::io::Result<()> {
            // SAFETY: both handles are valid for the duration of the call.
            let ok = unsafe { AssignProcessToJobObject(self.0, child.as_raw_handle() as HANDLE) };
            if ok == 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        }

        pub fn terminate(&self) {
            // SAFETY: the handle is valid until drop.
            unsafe {
                TerminateJobObject(self.0, 1);
            }
        }
    }

    impl Drop for Job {
        fn drop(&mut self) {
            // SAFETY: closing the last handle kills the remaining processes (KILL_ON_JOB_CLOSE).
            unsafe {
                CloseHandle(self.0);
            }
        }
    }
}

/// Whether the process whose pid is in `pid_file` is gone, waiting up to 5 s. A killed
/// grandchild is reparented and stays a zombie until init reaps it, which `kill -0` still
/// sees: a zombie counts as gone.
#[cfg(all(test, unix))]
pub fn gone(pid_file: &std::path::Path) -> bool {
    let pid = std::fs::read_to_string(pid_file).unwrap();
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(5);
    loop {
        let out = Command::new("ps")
            .args(["-o", "stat=", "-p", pid.trim()])
            .output()
            .unwrap();
        let stat = String::from_utf8_lossy(&out.stdout);
        if !out.status.success() || stat.trim().starts_with('Z') {
            return true;
        }
        if std::time::Instant::now() > deadline {
            return false;
        }
        std::thread::sleep(std::time::Duration::from_millis(50));
    }
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::time::{Duration, Instant};

    #[test]
    fn live_trees_are_registered_until_dropped() {
        let mut cmd = Command::new("sh");
        cmd.args(["-c", "sleep 30 & wait"]);
        let (mut child, tree) = spawn_tree(&mut cmd).unwrap();
        let pid = child.id();
        assert!(live_pids().contains(&pid));
        let start = Instant::now();
        kill_groups(&[pid]);
        assert!(!child.wait().unwrap().success());
        assert!(start.elapsed() < Duration::from_secs(10));
        drop(tree);
        assert!(!live_pids().contains(&pid));
    }
}
