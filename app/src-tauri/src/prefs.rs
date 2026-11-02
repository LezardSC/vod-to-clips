//! The streamer's preferences (subtitles, layout, editing): one JSON file in the app's config
//! dir, edited by the Preferences screen. The Python side owns its meaning and defaults
//! (`factory/prefs.py`); here it is only stored, and its path is given to every `factory` spawn
//! (`FACTORY_PREFS`) so `factory extract` can take a copy for the VOD being edited.

use std::path::{Path, PathBuf};

use crate::pipeline::Config;

pub const FILE: &str = "preferences.json";

pub fn path(dir: &Path) -> PathBuf {
    dir.join(FILE)
}

/// The saved preferences, if any (the frontend fills in the defaults).
pub fn load(dir: &Path) -> Option<String> {
    std::fs::read_to_string(path(dir)).ok()
}

/// Saves `json`, which must be a JSON object; written to a temporary file first so a crash
/// never leaves a half-written file.
pub fn save(dir: &Path, json: &str) -> std::io::Result<()> {
    let parsed: serde_json::Value = serde_json::from_str(json)
        .map_err(|e| std::io::Error::new(std::io::ErrorKind::InvalidData, e))?;
    if !parsed.is_object() {
        return Err(std::io::Error::new(
            std::io::ErrorKind::InvalidData,
            "preferences must be a JSON object",
        ));
    }
    std::fs::create_dir_all(dir)?;
    let tmp = dir.join(format!("{FILE}.tmp"));
    std::fs::write(&tmp, json)?;
    std::fs::rename(&tmp, path(dir))
}

/// `cfg` with `FACTORY_PREFS` pointing at the preferences file (which may not exist yet: the
/// factory then uses the defaults).
pub fn with_env(mut cfg: Config, dir: &Path) -> Config {
    cfg.env.push((
        "FACTORY_PREFS".to_owned(),
        path(dir).to_string_lossy().into_owned(),
    ));
    cfg
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn prefs_round_trip() {
        let dir = tempfile::tempdir().unwrap();
        let sub = dir.path().join("config");
        save(&sub, r#"{"subtitles":{"font":"bebas"}}"#).unwrap();
        assert_eq!(
            load(&sub).as_deref(),
            Some(r#"{"subtitles":{"font":"bebas"}}"#)
        );
        save(&sub, "{}").unwrap();
        assert_eq!(load(&sub).as_deref(), Some("{}"));
    }

    #[test]
    fn non_object_is_rejected() {
        let dir = tempfile::tempdir().unwrap();
        for bad in ["[1]", "x", "\"a\""] {
            let err = save(dir.path(), bad).unwrap_err();
            assert_eq!(err.kind(), std::io::ErrorKind::InvalidData);
        }
        assert_eq!(load(dir.path()), None);
    }

    #[test]
    fn missing_file_is_none() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(load(dir.path()), None);
    }

    #[test]
    fn factory_gets_the_prefs_path() {
        let tools = crate::setup::Tools {
            uv: PathBuf::from("uv"),
            ffmpeg_dir: None,
            downloader: PathBuf::from("dl"),
            project_dir: PathBuf::from("project"),
        };
        let cfg = Config::for_tools(&tools, PathBuf::from("claude"), PathBuf::from("clips"));
        let dir = Path::new("/cfg");
        let cfg = with_env(cfg, dir);
        let var = cfg
            .env
            .iter()
            .find(|(k, _)| k == "FACTORY_PREFS")
            .map(|(_, v)| v.clone());
        assert_eq!(var, Some(path(dir).to_string_lossy().into_owned()));
    }
}
