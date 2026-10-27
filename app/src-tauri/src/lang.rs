//! The language setting (French or English): the messages the person running the app reads, and
//! the language the streamer streams in. A VOD prepared from now on is transcribed in it and its
//! clips (subtitles, hooks, titles) are written in it; a VOD already prepared keeps the language it
//! was transcribed in. Strings that the skill or the Python side parse (`Render done:`, `keep 1, 3`,
//! `Work dir:`, `Clip language:`) are English whatever the setting: they are protocol.

use std::path::Path;
use std::sync::atomic::{AtomicU8, Ordering};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum Lang {
    Fr,
    #[default]
    En,
}

impl Lang {
    pub fn code(self) -> &'static str {
        match self {
            Lang::Fr => "fr",
            Lang::En => "en",
        }
    }

    pub fn parse(text: &str) -> Option<Lang> {
        match text.trim().to_ascii_lowercase().as_str() {
            "fr" => Some(Lang::Fr),
            "en" => Some(Lang::En),
            _ => None,
        }
    }
}

static CURRENT: AtomicU8 = AtomicU8::new(0);

pub fn current() -> Lang {
    if CURRENT.load(Ordering::Relaxed) == 1 {
        Lang::Fr
    } else {
        Lang::En
    }
}

pub fn set_current(lang: Lang) {
    CURRENT.store(u8::from(lang == Lang::Fr), Ordering::Relaxed);
}

/// `fr` or `en` according to `lang`.
pub fn tr_in<'a>(lang: Lang, fr: &'a str, en: &'a str) -> &'a str {
    match lang {
        Lang::Fr => fr,
        Lang::En => en,
    }
}

/// `format!` in the language chosen in the app: `tr_fmt!("fr {}", "en {}", arg)`.
#[macro_export]
macro_rules! tr_fmt {
    ($fr:literal, $en:literal $(, $arg:expr)* $(,)?) => {
        if $crate::lang::current() == $crate::lang::Lang::En {
            format!($en $(, $arg)*)
        } else {
            format!($fr $(, $arg)*)
        }
    };
}

/// `fr` or `en` according to the language chosen in the app.
pub fn tr(fr: &'static str, en: &'static str) -> &'static str {
    tr_in(current(), fr, en)
}

const FILE: &str = "lang.txt";

/// The language saved by a previous launch, if any.
pub fn load(dir: &Path) -> Option<Lang> {
    Lang::parse(&std::fs::read_to_string(dir.join(FILE)).ok()?)
}

pub fn save(dir: &Path, lang: Lang) -> std::io::Result<()> {
    std::fs::create_dir_all(dir)?;
    std::fs::write(dir.join(FILE), lang.code())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lang_is_persisted_between_launches() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(load(dir.path()), None);
        save(dir.path(), Lang::En).unwrap();
        assert_eq!(load(dir.path()), Some(Lang::En));
        save(dir.path(), Lang::Fr).unwrap();
        assert_eq!(load(dir.path()), Some(Lang::Fr));
    }

    #[test]
    fn unknown_saved_language_is_ignored() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join(FILE), "de").unwrap();
        assert_eq!(load(dir.path()), None);
    }

    #[test]
    fn default_language_is_english() {
        assert_eq!(Lang::default(), Lang::En);
        assert_eq!(current(), Lang::En);
    }

    #[test]
    fn tr_in_picks_the_language() {
        assert_eq!(tr_in(Lang::Fr, "bonjour", "hello"), "bonjour");
        assert_eq!(tr_in(Lang::En, "bonjour", "hello"), "hello");
    }
}
