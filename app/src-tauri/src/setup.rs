//! First launch: copy the bundled project, download ffmpeg and TwitchDownloaderCLI, sync
//! the Python env. Each step is done only once its marker exists; the marker is written
//! after verification and holds a stamp, so a new pinned version or a changed bundle reruns
//! the step.

use std::fs::File;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::Duration;

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use crate::lang::tr;
use crate::proc;
use crate::tr_fmt;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub enum SetupStep {
    CopyProject,
    DownloadFfmpeg,
    DownloadTwitchDownloader,
    SyncPython,
}

#[derive(Debug, Clone, Deserialize)]
pub struct ToolSpec {
    pub name: String,
    pub version: String,
    pub url: String,
    pub sha256: String,
    /// Path of the executable inside the archive.
    pub exe: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Manifest {
    /// `None` on Linux: ffmpeg comes from the distribution (a dependency of the .deb).
    pub ffmpeg: Option<ToolSpec>,
    pub twitch_downloader: ToolSpec,
}

impl Manifest {
    /// The pinned `tools.toml` built into the app, for this OS.
    pub fn bundled() -> Manifest {
        let os = if cfg!(windows) { "windows" } else { "linux" };
        Manifest::parse(include_str!("../tools.toml"), os)
    }

    /// The `[<os>.*]` tables of a manifest.
    pub fn parse(text: &str, os: &str) -> Manifest {
        let mut all: std::collections::HashMap<String, Manifest> =
            toml::from_str(text).expect("tools.toml is valid");
        all.remove(os).expect("tools.toml has a table for this OS")
    }
}

/// A sentence for the user, in the app's language.
#[derive(Debug, Clone, PartialEq)]
pub struct SetupError(pub String);

impl std::fmt::Display for SetupError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for SetupError {}

#[derive(Debug, Clone, PartialEq)]
pub struct Tools {
    pub uv: PathBuf,
    /// `None` when ffmpeg comes from the system PATH.
    pub ffmpeg_dir: Option<PathBuf>,
    pub downloader: PathBuf,
    pub project_dir: PathBuf,
}

const UV: &str = if cfg!(windows) { "uv.exe" } else { "uv" };

/// What the installer puts in the resources dir next to `uv`, copied to `data_dir/project`.
const PROJECT_ENTRIES: [&str; 6] = [
    ".claude",
    "factory",
    "models",
    "pyproject.toml",
    "uv.lock",
    ".python-version",
];

const STEPS: [SetupStep; 4] = [
    SetupStep::CopyProject,
    SetupStep::DownloadFfmpeg,
    SetupStep::DownloadTwitchDownloader,
    SetupStep::SyncPython,
];

impl SetupStep {
    fn key(self) -> &'static str {
        match self {
            SetupStep::CopyProject => "project",
            SetupStep::DownloadFfmpeg => "ffmpeg",
            SetupStep::DownloadTwitchDownloader => "twitch_downloader",
            SetupStep::SyncPython => "python",
        }
    }
}

/// Where everything lives once set up.
pub fn tools(data_dir: &Path, manifest: &Manifest) -> Tools {
    let ffmpeg_dir = manifest.ffmpeg.as_ref().map(|spec| {
        let exe = data_dir.join("tools/ffmpeg").join(&spec.exe);
        exe.parent().expect("exe has a parent").to_path_buf()
    });
    Tools {
        uv: data_dir.join("bin").join(UV),
        ffmpeg_dir,
        downloader: data_dir
            .join("tools/twitch_downloader")
            .join(&manifest.twitch_downloader.exe),
        project_dir: data_dir.join("project"),
    }
}

/// Steps still to run, in order. `gpu` decides which Python env counts as done.
pub fn missing_steps(
    data_dir: &Path,
    resources: &Path,
    manifest: &Manifest,
    gpu: bool,
) -> Vec<SetupStep> {
    let mut missing: Vec<SetupStep> = STEPS
        .into_iter()
        .filter(|&step| step != SetupStep::DownloadFfmpeg || manifest.ffmpeg.is_some())
        .filter(|&step| {
            let marker = std::fs::read_to_string(marker(data_dir, step));
            let Ok(marker) = marker else { return true };
            // Nothing bundled (`tauri dev`): the version is all there is to compare.
            if step == SetupStep::CopyProject && bundle_hash(resources).is_none() {
                return marker.split(' ').next() != Some(env!("CARGO_PKG_VERSION"));
            }
            marker != stamp(data_dir, resources, manifest, gpu, step)
        })
        .collect();
    // A fresh copy of the project may bring a new lockfile.
    if missing.first() == Some(&SetupStep::CopyProject) && !missing.contains(&SetupStep::SyncPython)
    {
        missing.push(SetupStep::SyncPython);
    }
    missing
}

fn marker(data_dir: &Path, step: SetupStep) -> PathBuf {
    data_dir.join("setup").join(format!("{}.done", step.key()))
}

fn stamp(
    data_dir: &Path,
    resources: &Path,
    manifest: &Manifest,
    gpu: bool,
    step: SetupStep,
) -> String {
    match step {
        SetupStep::CopyProject => format!(
            "{} {}",
            env!("CARGO_PKG_VERSION"),
            bundle_hash(resources).unwrap_or_default()
        ),
        SetupStep::DownloadFfmpeg => manifest
            .ffmpeg
            .as_ref()
            .map(|spec| spec.sha256.to_lowercase())
            .unwrap_or_default(),
        SetupStep::DownloadTwitchDownloader => manifest.twitch_downloader.sha256.to_lowercase(),
        SetupStep::SyncPython => {
            let lock = std::fs::read(data_dir.join("project/uv.lock"));
            let lock = lock.map(|b| sha256_hex(&b)).unwrap_or_default();
            format!("{lock} {}", if gpu { "cuda" } else { "cpu" })
        }
    }
}

/// Hash of everything `copy_project` copies, `None` when some of it is not there.
fn bundle_hash(resources: &Path) -> Option<String> {
    let mut hasher = Sha256::new();
    for entry in PROJECT_ENTRIES.into_iter().chain([UV]) {
        hash_tree(&resources.join(entry), Path::new(entry), &mut hasher)?;
    }
    Some(to_hex(&hasher.finalize()))
}

fn hash_tree(src: &Path, name: &Path, hasher: &mut Sha256) -> Option<()> {
    if src.is_dir() {
        let mut entries = std::fs::read_dir(src)
            .ok()?
            .map(|entry| entry.map(|e| e.file_name()))
            .collect::<Result<Vec<_>, _>>()
            .ok()?;
        entries.sort();
        for entry in entries.iter().filter(|e| *e != "__pycache__") {
            hash_tree(&src.join(entry), &name.join(entry), hasher)?;
        }
    } else {
        let bytes = std::fs::read(src).ok()?;
        hasher.update(name.to_string_lossy().as_bytes());
        hasher.update((bytes.len() as u64).to_le_bytes());
        hasher.update(&bytes);
    }
    Some(())
}

fn write_marker(
    data_dir: &Path,
    resources: &Path,
    manifest: &Manifest,
    gpu: bool,
    step: SetupStep,
) -> Result<(), SetupError> {
    let path = marker(data_dir, step);
    create_dir(path.parent().expect("marker has a parent"))?;
    std::fs::write(&path, stamp(data_dir, resources, manifest, gpu, step))
        .map_err(|e| write_error(&path, e))
}

/// `nvidia-smi -L` exits 0 and lists a GPU.
pub fn detect_nvidia() -> bool {
    proc::hidden("nvidia-smi")
        .arg("-L")
        .stdin(Stdio::null())
        .output()
        .map(|out| out.status.success() && String::from_utf8_lossy(&out.stdout).contains("GPU"))
        .unwrap_or(false)
}

pub fn sync_args(gpu: bool) -> Vec<String> {
    let mut args = vec!["sync".to_owned(), "--frozen".to_owned()];
    if gpu {
        args.extend(["--extra".to_owned(), "cuda".to_owned()]);
    }
    args
}

fn sha256_hex(bytes: &[u8]) -> String {
    to_hex(&Sha256::digest(bytes))
}

fn to_hex(digest: &[u8]) -> String {
    digest.iter().map(|b| format!("{b:02x}")).collect()
}

pub fn verify_sha256(path: &Path, expected_hex: &str) -> Result<(), SetupError> {
    let mut file = File::open(path).map_err(|e| read_error(path, e))?;
    let mut hasher = Sha256::new();
    let mut buf = vec![0u8; 64 * 1024];
    loop {
        let n = file.read(&mut buf).map_err(|e| read_error(path, e))?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    if to_hex(&hasher.finalize()) == expected_hex.to_lowercase() {
        Ok(())
    } else {
        let name = path.file_name().unwrap_or_default().to_string_lossy();
        Err(corrupt(&name))
    }
}

/// Downloads `url` to `dest` through `dest.part`, checking the SHA-256 on the way.
/// On any failure nothing is left at `dest` or `dest.part`.
pub fn download(
    url: &str,
    dest: &Path,
    sha256: &str,
    name: &str,
    progress: impl Fn(u64, Option<u64>),
) -> Result<(), SetupError> {
    let part = dest.with_extension("part");
    let result = download_to(url, &part, sha256, name, progress)
        .and_then(|()| std::fs::rename(&part, dest).map_err(|e| write_error(dest, e)));
    if result.is_err() {
        let _ = std::fs::remove_file(&part);
    }
    result
}

fn download_to(
    url: &str,
    part: &Path,
    sha256: &str,
    name: &str,
    progress: impl Fn(u64, Option<u64>),
) -> Result<(), SetupError> {
    let offline = || {
        SetupError(tr_fmt!(
            "Pas de connexion Internet : impossible de télécharger {name}.",
            "No Internet connection: cannot download {name}."
        ))
    };
    let client = reqwest::blocking::Client::builder()
        .connect_timeout(Duration::from_secs(20))
        // Blocking reqwest applies this to each read, not to the whole download.
        .timeout(Duration::from_secs(60))
        .build()
        .map_err(|_| offline())?;
    let mut response = client.get(url).send().map_err(|e| {
        if e.is_connect() || e.is_timeout() {
            offline()
        } else {
            SetupError(tr_fmt!(
                "Le téléchargement de {name} a échoué : {e}",
                "Downloading {name} failed: {e}"
            ))
        }
    })?;
    if !response.status().is_success() {
        return Err(SetupError(tr_fmt!(
            "Le téléchargement de {name} a échoué (HTTP {}).",
            "Downloading {name} failed (HTTP {}).",
            response.status().as_u16()
        )));
    }
    let total = response.content_length();
    create_dir(part.parent().expect("download has a parent"))?;
    let mut file = File::create(part).map_err(|e| write_error(part, e))?;
    let mut hasher = Sha256::new();
    let mut buf = vec![0u8; 64 * 1024];
    let mut done = 0u64;
    loop {
        let n = response.read(&mut buf).map_err(|_| {
            SetupError(tr_fmt!(
                "Connexion perdue pendant le téléchargement de {name}.",
                "Connection lost while downloading {name}."
            ))
        })?;
        if n == 0 {
            break;
        }
        file.write_all(&buf[..n])
            .map_err(|e| write_error(part, e))?;
        hasher.update(&buf[..n]);
        done += n as u64;
        progress(done, total);
    }
    file.flush().map_err(|e| write_error(part, e))?;
    if to_hex(&hasher.finalize()) != sha256.to_lowercase() {
        return Err(corrupt(name));
    }
    Ok(())
}

/// Runs every missing step, then returns where the tools are.
/// `resources` holds the bundled project files and `uv`.
pub fn run(
    data_dir: &Path,
    resources: &Path,
    manifest: &Manifest,
    gpu: bool,
    progress: impl Fn(SetupStep, f32),
) -> Result<Tools, SetupError> {
    let tools = tools(data_dir, manifest);
    for step in missing_steps(data_dir, resources, manifest, gpu) {
        progress(step, 0.0);
        match step {
            SetupStep::CopyProject => copy_project(resources, &tools)?,
            SetupStep::DownloadFfmpeg => {
                let spec = manifest
                    .ffmpeg
                    .as_ref()
                    .expect("only listed with an ffmpeg");
                install_tool(data_dir, step, spec, |f| progress(step, f))?
            }
            SetupStep::DownloadTwitchDownloader => {
                install_tool(data_dir, step, &manifest.twitch_downloader, |f| {
                    progress(step, f)
                })?
            }
            SetupStep::SyncPython => sync_python(&tools, gpu)?,
        }
        write_marker(data_dir, resources, manifest, gpu, step)?;
        progress(step, 1.0);
    }
    Ok(tools)
}

fn copy_project(resources: &Path, tools: &Tools) -> Result<(), SetupError> {
    let missing = || {
        SetupError(
            tr(
                "Des fichiers de l'application manquent : réinstalle VOD to Clips.",
                "Application files are missing: reinstall VOD to Clips.",
            )
            .into(),
        )
    };
    create_dir(&tools.project_dir)?;
    for entry in PROJECT_ENTRIES {
        let src = resources.join(entry);
        if !src.exists() {
            return Err(missing());
        }
        let dest = tools.project_dir.join(entry);
        remove(&dest)?;
        copy_tree(&src, &dest)?;
    }
    let uv = resources.join(UV);
    if !uv.exists() {
        return Err(missing());
    }
    create_dir(tools.uv.parent().expect("uv has a parent"))?;
    std::fs::copy(&uv, &tools.uv).map_err(|e| write_error(&tools.uv, e))?;
    Ok(())
}

fn copy_tree(src: &Path, dest: &Path) -> Result<(), SetupError> {
    if src.is_dir() {
        create_dir(dest)?;
        for entry in std::fs::read_dir(src).map_err(|e| read_error(src, e))? {
            let entry = entry.map_err(|e| read_error(src, e))?;
            if entry.file_name() == "__pycache__" {
                continue;
            }
            copy_tree(&entry.path(), &dest.join(entry.file_name()))?;
        }
        Ok(())
    } else {
        std::fs::copy(src, dest)
            .map(|_| ())
            .map_err(|e| write_error(dest, e))
    }
}

/// Downloads, verifies and unpacks one tool into `data_dir/tools/<key>`.
fn install_tool(
    data_dir: &Path,
    step: SetupStep,
    spec: &ToolSpec,
    progress: impl Fn(f32),
) -> Result<(), SetupError> {
    let archive = data_dir
        .join("downloads")
        .join(format!("{}.zip", step.key()));
    download(
        &spec.url,
        &archive,
        &spec.sha256,
        &spec.name,
        |done, total| {
            if let Some(total) = total.filter(|&t| t > 0) {
                progress(0.9 * done as f32 / total as f32);
            }
        },
    )?;
    let dest = data_dir.join("tools").join(step.key());
    let result = unpack(&archive, &dest, spec);
    let _ = std::fs::remove_file(&archive);
    if result.is_err() {
        let _ = remove(&dest);
    }
    result
}

fn unpack(archive: &Path, dest: &Path, spec: &ToolSpec) -> Result<(), SetupError> {
    let bad = || {
        SetupError(tr_fmt!(
            "L'archive de {} est illisible.",
            "The {} archive is unreadable.",
            spec.name
        ))
    };
    remove(dest)?;
    let file = File::open(archive).map_err(|e| read_error(archive, e))?;
    let mut zip = zip::ZipArchive::new(file).map_err(|_| bad())?;
    zip.extract(dest).map_err(|_| bad())?;
    let exe = dest.join(&spec.exe);
    if !exe.is_file() {
        return Err(bad());
    }
    // Zips made on Windows carry no unix mode.
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&exe, std::fs::Permissions::from_mode(0o755))
            .map_err(|e| write_error(&exe, e))?;
    }
    Ok(())
}

fn sync_python(tools: &Tools, gpu: bool) -> Result<(), SetupError> {
    let mut cmd = proc::hidden(&tools.uv);
    cmd.args(sync_args(gpu))
        .current_dir(&tools.project_dir)
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    // In a job object: closing the app while the (multi-GB) sync runs kills it too.
    let (child, _tree) = proc::spawn_tree(&mut cmd).map_err(|e| {
        SetupError(tr_fmt!(
            "Impossible de lancer uv : {e}",
            "Cannot start uv: {e}"
        ))
    })?;
    let out = child.wait_with_output().map_err(|e| {
        SetupError(tr_fmt!(
            "Impossible de lancer uv : {e}",
            "Cannot start uv: {e}"
        ))
    })?;
    if out.status.success() {
        return Ok(());
    }
    let stderr = String::from_utf8_lossy(&out.stderr);
    let stderr = stderr.trim();
    let start = stderr.char_indices().rev().nth(1499).map_or(0, |(i, _)| i);
    let tail = &stderr[start..];
    Err(SetupError(tr_fmt!(
        "L'installation de Python a échoué.\n{tail}",
        "Installing Python failed.\n{tail}"
    )))
}

fn corrupt(name: &str) -> SetupError {
    SetupError(tr_fmt!(
        "Fichier téléchargé corrompu ({name}) : il a été supprimé, réessaie plus tard.",
        "Downloaded file is corrupt ({name}): it was deleted, try again later."
    ))
}

fn create_dir(dir: &Path) -> Result<(), SetupError> {
    std::fs::create_dir_all(dir).map_err(|e| write_error(dir, e))
}

fn remove(path: &Path) -> Result<(), SetupError> {
    let result = if path.is_dir() {
        std::fs::remove_dir_all(path)
    } else if path.exists() {
        std::fs::remove_file(path)
    } else {
        Ok(())
    };
    result.map_err(|e| write_error(path, e))
}

fn read_error(path: &Path, e: std::io::Error) -> SetupError {
    SetupError(tr_fmt!(
        "Impossible de lire {} : {e}",
        "Cannot read {}: {e}",
        path.display()
    ))
}

fn write_error(path: &Path, e: std::io::Error) -> SetupError {
    SetupError(tr_fmt!(
        "Impossible d'écrire {} : {e}",
        "Cannot write {}: {e}",
        path.display()
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use sha2::{Digest, Sha256};
    use std::collections::HashMap;
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::sync::{Arc, Mutex};

    const UV_NAME: &str = if cfg!(windows) { "uv.exe" } else { "uv" };

    fn hex(bytes: &[u8]) -> String {
        Sha256::digest(bytes)
            .iter()
            .map(|b| format!("{b:02x}"))
            .collect()
    }

    /// Serves `routes` (path -> body) over HTTP on a loopback port until the test ends.
    fn serve(routes: HashMap<&'static str, Vec<u8>>) -> String {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}", listener.local_addr().unwrap());
        std::thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { continue };
                let mut req = Vec::new();
                let mut buf = [0u8; 1024];
                while !req.windows(4).any(|w| w == b"\r\n\r\n") {
                    let Ok(n) = stream.read(&mut buf) else { break };
                    if n == 0 {
                        break;
                    }
                    req.extend_from_slice(&buf[..n]);
                }
                let req = String::from_utf8_lossy(&req);
                let path = req.split_whitespace().nth(1).unwrap_or("/");
                let reply = match routes.get(path) {
                    Some(body) => {
                        let head = format!(
                            "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                            body.len()
                        );
                        [head.as_bytes(), body].concat()
                    }
                    None => {
                        b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                            .to_vec()
                    }
                };
                let _ = stream.write_all(&reply);
            }
        });
        url
    }

    fn zip_with(files: &[(&str, &[u8])]) -> Vec<u8> {
        let mut out = std::io::Cursor::new(Vec::new());
        let mut zip = zip::ZipWriter::new(&mut out);
        for (name, data) in files {
            zip.start_file(*name, zip::write::SimpleFileOptions::default())
                .unwrap();
            zip.write_all(data).unwrap();
        }
        zip.finish().unwrap();
        out.into_inner()
    }

    fn spec(name: &str, url: String, body: &[u8], exe: &str) -> ToolSpec {
        ToolSpec {
            name: name.into(),
            version: "1".into(),
            url,
            sha256: hex(body),
            exe: exe.into(),
        }
    }

    /// A resources dir like the installer's: project files plus a fake `uv` that records
    /// its arguments in the project dir.
    fn resources() -> tempfile::TempDir {
        let dir = tempfile::tempdir().unwrap();
        let r = dir.path();
        for d in ["factory", ".claude/skills/clips", "models"] {
            std::fs::create_dir_all(r.join(d)).unwrap();
        }
        std::fs::write(r.join("factory/__init__.py"), "").unwrap();
        std::fs::create_dir_all(r.join("factory/__pycache__")).unwrap();
        std::fs::write(r.join("factory/__pycache__/x.pyc"), "").unwrap();
        std::fs::write(r.join(".claude/skills/clips/SKILL.md"), "skill").unwrap();
        std::fs::write(r.join("models/face.onnx"), "model").unwrap();
        std::fs::write(r.join("pyproject.toml"), "[project]").unwrap();
        std::fs::write(r.join("uv.lock"), "lock v1").unwrap();
        std::fs::write(r.join(".python-version"), "3.12").unwrap();
        std::fs::write(r.join(UV_NAME), "#!/bin/sh\necho \"$@\" > uv_args.txt\n").unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::set_permissions(r.join(UV_NAME), std::fs::Permissions::from_mode(0o755))
                .unwrap();
        }
        dir
    }

    fn manifest_served(ffmpeg_body: &[u8]) -> Manifest {
        let ffmpeg = zip_with(&[
            ("ff/bin/ffmpeg.exe", b"ffmpeg"),
            ("ff/bin/ffprobe.exe", b"ffprobe"),
        ]);
        let tdl = zip_with(&[("TwitchDownloaderCLI.exe", b"tdl")]);
        let url = serve(HashMap::from([
            ("/ffmpeg.zip", ffmpeg_body.to_vec()),
            ("/tdl.zip", tdl.clone()),
        ]));
        Manifest {
            ffmpeg: Some(spec(
                "ffmpeg",
                format!("{url}/ffmpeg.zip"),
                &ffmpeg,
                "ff/bin/ffmpeg.exe",
            )),
            twitch_downloader: spec(
                "TwitchDownloaderCLI",
                format!("{url}/tdl.zip"),
                &tdl,
                "TwitchDownloaderCLI.exe",
            ),
        }
    }

    const TOOLS: &str = include_str!("../tools.toml");

    #[test]
    fn bundled_manifest_is_pinned() {
        for os in ["windows", "linux"] {
            let m = Manifest::parse(TOOLS, os);
            for t in m.ffmpeg.iter().chain([&m.twitch_downloader]) {
                assert!(t.url.starts_with("https://github.com/"), "{}", t.url);
                assert!(t.url.contains(&t.version), "{}", t.url);
                assert_eq!(t.sha256.len(), 64);
                assert_eq!(t.exe.ends_with(".exe"), os == "windows", "{}", t.exe);
            }
        }
    }

    #[test]
    fn manifest_has_both_oses() {
        assert!(Manifest::parse(TOOLS, "windows").ffmpeg.is_some());
        let linux = Manifest::parse(TOOLS, "linux");
        assert!(linux.ffmpeg.is_none());
        assert_eq!(linux.twitch_downloader.exe, "TwitchDownloaderCLI");
    }

    #[test]
    fn no_ffmpeg_step_without_ffmpeg() {
        let data = tempfile::tempdir().unwrap();
        let mut m = Manifest::parse(TOOLS, "windows");
        m.ffmpeg = None;
        assert_eq!(
            missing_steps(data.path(), data.path(), &m, false),
            [
                SetupStep::CopyProject,
                SetupStep::DownloadTwitchDownloader,
                SetupStep::SyncPython
            ]
        );
        assert_eq!(tools(data.path(), &m).ffmpeg_dir, None);
    }

    #[cfg(unix)]
    #[test]
    fn unpacked_exe_is_executable() {
        use std::os::unix::fs::PermissionsExt;
        let dir = tempfile::tempdir().unwrap();
        let archive = dir.path().join("a.zip");
        std::fs::write(&archive, zip_with(&[("tdl", b"tdl")])).unwrap();
        let dest = dir.path().join("out");
        unpack(&archive, &dest, &spec("tdl", String::new(), b"", "tdl")).unwrap();
        let mode = std::fs::metadata(dest.join("tdl"))
            .unwrap()
            .permissions()
            .mode();
        assert_ne!(mode & 0o111, 0, "{mode:o}");
    }

    #[test]
    fn unreadable_archive_is_a_sentence() {
        let dir = tempfile::tempdir().unwrap();
        let archive = dir.path().join("a.zip");
        std::fs::write(&archive, b"not a zip").unwrap();
        let err = unpack(
            &archive,
            &dir.path().join("out"),
            &spec("ffmpeg", String::new(), b"", "ffmpeg.exe"),
        )
        .unwrap_err();
        assert_eq!(err.0, "The ffmpeg archive is unreadable.");
    }

    #[test]
    fn missing_steps_all_when_empty_dir() {
        let data = tempfile::tempdir().unwrap();
        assert_eq!(
            missing_steps(
                data.path(),
                data.path(),
                &Manifest::parse(TOOLS, "windows"),
                false
            ),
            [
                SetupStep::CopyProject,
                SetupStep::DownloadFfmpeg,
                SetupStep::DownloadTwitchDownloader,
                SetupStep::SyncPython
            ]
        );
    }

    #[test]
    fn verify_sha256_rejects_mismatch() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("f.zip");
        std::fs::write(&file, b"hello").unwrap();
        assert_eq!(verify_sha256(&file, &hex(b"hello")), Ok(()));
        assert_eq!(verify_sha256(&file, &hex(b"hello").to_uppercase()), Ok(()));
        let err = verify_sha256(&file, &hex(b"other")).unwrap_err();
        assert!(err.0.contains("corrupt"), "{err}");
    }

    #[test]
    fn sync_args_cpu_and_gpu() {
        assert_eq!(sync_args(false), ["sync", "--frozen"]);
        assert_eq!(sync_args(true), ["sync", "--frozen", "--extra", "cuda"]);
    }

    #[test]
    fn download_reports_progress_and_verifies() {
        let body = vec![7u8; 200_000];
        let url = serve(HashMap::from([("/a.zip", body.clone())]));
        let dir = tempfile::tempdir().unwrap();
        let dest = dir.path().join("sub/a.zip");
        let seen = Arc::new(Mutex::new(Vec::new()));
        let log = seen.clone();
        download(
            &format!("{url}/a.zip"),
            &dest,
            &hex(&body),
            "ffmpeg",
            move |done, total| log.lock().unwrap().push((done, total)),
        )
        .unwrap();
        assert_eq!(std::fs::read(&dest).unwrap(), body);
        let seen = seen.lock().unwrap();
        assert_eq!(seen.last(), Some(&(200_000, Some(200_000))));
        assert!(seen.windows(2).all(|w| w[0].0 <= w[1].0));
    }

    #[test]
    fn download_corrupt_removes_the_file() {
        let url = serve(HashMap::from([("/a.zip", b"tampered".to_vec())]));
        let dir = tempfile::tempdir().unwrap();
        let dest = dir.path().join("a.zip");
        let err = download(
            &format!("{url}/a.zip"),
            &dest,
            &hex(b"genuine"),
            "ffmpeg",
            |_, _| {},
        )
        .unwrap_err();
        assert!(
            err.0.contains("corrupt") && err.0.contains("ffmpeg"),
            "{err}"
        );
        assert_eq!(
            std::fs::read_dir(dir.path()).unwrap().count(),
            0,
            "nothing left behind"
        );
    }

    #[test]
    fn download_http_error_is_a_sentence() {
        let url = serve(HashMap::new());
        let dir = tempfile::tempdir().unwrap();
        let err = download(
            &format!("{url}/a.zip"),
            &dir.path().join("a.zip"),
            &hex(b""),
            "ffmpeg",
            |_, _| {},
        )
        .unwrap_err();
        assert!(err.0.contains("404") && err.0.contains("ffmpeg"), "{err}");
    }

    #[test]
    fn download_offline_gives_a_sentence() {
        let dir = tempfile::tempdir().unwrap();
        // Port 1 on loopback: nothing listens, the connection is refused at once.
        let err = download(
            "http://127.0.0.1:1/a.zip",
            &dir.path().join("a.zip"),
            &hex(b""),
            "ffmpeg",
            |_, _| {},
        )
        .unwrap_err();
        assert_eq!(err.0, "No Internet connection: cannot download ffmpeg.");
    }

    #[test]
    fn marker_after_verify_only() {
        let res = resources();
        let data = tempfile::tempdir().unwrap();
        let manifest = manifest_served(b"not the zip we pinned");
        let err = run(data.path(), res.path(), &manifest, false, |_, _| {}).unwrap_err();
        assert!(err.0.contains("corrupt"), "{err}");
        assert_eq!(
            missing_steps(data.path(), res.path(), &manifest, false),
            [
                SetupStep::DownloadFfmpeg,
                SetupStep::DownloadTwitchDownloader,
                SetupStep::SyncPython
            ]
        );
        assert!(!data.path().join("tools/ffmpeg").exists());
    }

    /// Downloads the real pinned archives (~170 MB): `cargo test -- --ignored`.
    #[test]
    #[ignore]
    fn bundled_tools_download_and_match() {
        let dir = tempfile::tempdir().unwrap();
        let m = Manifest::bundled();
        for t in m.ffmpeg.iter().chain([&m.twitch_downloader]) {
            let dest = dir.path().join(format!("{}.zip", t.name));
            download(&t.url, &dest, &t.sha256, &t.name, |_, _| {}).unwrap();
            let zip = zip::ZipArchive::new(File::open(&dest).unwrap()).unwrap();
            assert!(
                zip.file_names()
                    .any(|n| n.is_ok_and(|n| n == t.exe.as_str())),
                "{} not in {}",
                t.exe,
                t.url
            );
        }
    }

    #[cfg(unix)]
    #[test]
    fn run_does_every_step_once() {
        let res = resources();
        let data = tempfile::tempdir().unwrap();
        let ffmpeg = zip_with(&[
            ("ff/bin/ffmpeg.exe", b"ffmpeg"),
            ("ff/bin/ffprobe.exe", b"ffprobe"),
        ]);
        let manifest = manifest_served(&ffmpeg);
        let steps = Arc::new(Mutex::new(Vec::new()));
        let log = steps.clone();
        let tools = run(data.path(), res.path(), &manifest, true, move |step, f| {
            log.lock().unwrap().push((step, f))
        })
        .unwrap();

        assert_eq!(tools, super::tools(data.path(), &manifest));
        let project = &tools.project_dir;
        assert_eq!(
            std::fs::read_to_string(project.join(".claude/skills/clips/SKILL.md")).unwrap(),
            "skill"
        );
        assert!(project.join("models/face.onnx").exists());
        assert!(!project.join("factory/__pycache__").exists());
        assert_eq!(
            std::fs::read(tools.ffmpeg_dir.as_ref().unwrap().join("ffprobe.exe")).unwrap(),
            b"ffprobe"
        );
        assert_eq!(std::fs::read(&tools.downloader).unwrap(), b"tdl");
        assert!(tools.uv.exists());
        assert_eq!(
            std::fs::read_to_string(project.join("uv_args.txt")).unwrap(),
            "sync --frozen --extra cuda\n"
        );
        assert!(
            !data
                .path()
                .join("downloads")
                .read_dir()
                .map(|mut d| d.next().is_some())
                .unwrap_or(false)
        );

        let steps = steps.lock().unwrap();
        for step in [
            SetupStep::CopyProject,
            SetupStep::DownloadFfmpeg,
            SetupStep::DownloadTwitchDownloader,
            SetupStep::SyncPython,
        ] {
            assert!(steps.contains(&(step, 1.0)), "{step:?} not finished");
        }
        assert!(missing_steps(data.path(), res.path(), &manifest, true).is_empty());
        // CPU and GPU envs differ: switching reruns only the sync.
        assert_eq!(
            missing_steps(data.path(), res.path(), &manifest, false),
            [SetupStep::SyncPython]
        );
        // A new lockfile in a new app version reruns the sync too.
        std::fs::write(project.join("uv.lock"), "lock v2").unwrap();
        assert_eq!(
            missing_steps(data.path(), res.path(), &manifest, true),
            [SetupStep::SyncPython]
        );
    }

    /// A same-version build (a test install) must not keep running the previous Python.
    #[cfg(unix)]
    #[test]
    fn changed_bundle_refreshes_the_project() {
        let res = resources();
        let data = tempfile::tempdir().unwrap();
        let manifest = manifest_served(&zip_with(&[
            ("ff/bin/ffmpeg.exe", b"ffmpeg"),
            ("ff/bin/ffprobe.exe", b"ffprobe"),
        ]));
        let tools = run(data.path(), res.path(), &manifest, false, |_, _| {}).unwrap();
        let project = &tools.project_dir;
        std::fs::create_dir(project.join("work")).unwrap();
        std::fs::write(project.join("work/cache"), "keep").unwrap();

        // The same bundle, apart from bytecode that is never copied: nothing to do.
        std::fs::write(res.path().join("factory/__pycache__/y.pyc"), "").unwrap();
        assert_eq!(missing_steps(data.path(), res.path(), &manifest, false), []);

        std::fs::write(res.path().join("factory/cli.py"), "new").unwrap();
        assert_eq!(
            missing_steps(data.path(), res.path(), &manifest, false),
            [SetupStep::CopyProject, SetupStep::SyncPython]
        );
        run(data.path(), res.path(), &manifest, false, |_, _| {}).unwrap();
        assert_eq!(
            std::fs::read_to_string(project.join("factory/cli.py")).unwrap(),
            "new"
        );
        assert_eq!(
            std::fs::read_to_string(project.join("work/cache")).unwrap(),
            "keep"
        );
        assert_eq!(missing_steps(data.path(), res.path(), &manifest, false), []);
    }

    /// `tauri dev` bundles nothing and shares the installed app's data dir.
    #[cfg(unix)]
    #[test]
    fn run_without_a_bundle_keeps_the_copied_project() {
        let res = resources();
        let data = tempfile::tempdir().unwrap();
        let manifest = manifest_served(&zip_with(&[
            ("ff/bin/ffmpeg.exe", b"ffmpeg"),
            ("ff/bin/ffprobe.exe", b"ffprobe"),
        ]));
        run(data.path(), res.path(), &manifest, false, |_, _| {}).unwrap();
        let nothing = tempfile::tempdir().unwrap();
        assert_eq!(
            missing_steps(data.path(), nothing.path(), &manifest, false),
            []
        );
    }
}
