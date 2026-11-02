"""The streamer's preferences (docs/2026-11-02-preferences-design.md).

The app saves them in its config dir and passes the path as FACTORY_PREFS. `factory extract` (the start of a
VOD's editing) copies the effective preferences into the work dir; every later step for that VOD reads only
that snapshot, so changing Preferences never alters clips already being edited or finished."""

import json
import math
from pathlib import Path
from typing import Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import config

HEX = r"^#[0-9A-F]{6}$"


class _P(BaseModel):
    model_config = ConfigDict(extra="ignore")

    @classmethod
    def lenient(cls, data) -> "_P":
        """The fields of `data` that validate, defaults for the others (and for anything that is not a dict)."""
        if not isinstance(data, dict):
            return cls()
        kept = {}
        for name in cls.model_fields:
            if name not in data:
                continue
            try:
                cls.model_validate({name: data[name]})
            except ValidationError:
                continue
            kept[name] = data[name]
        return cls.model_validate(kept)


class SubtitlePrefs(_P):
    font: str = "anton"
    size: int = Field(100, ge=70, le=140)
    y: int = config.SUB_POS[1]
    mode: Literal["one", "group"] = "group"
    words: int = Field(3, ge=2, le=4)
    highlight: bool = True
    text_color: str = Field("#FFFFFF", pattern=HEX)
    highlight_color: str = Field(config.SUB_HIGHLIGHT, pattern=HEX)
    content_color: str = Field(config.SUB_HIGHLIGHT_CONTENT, pattern=HEX)

    @classmethod
    def lenient(cls, data) -> "SubtitlePrefs":
        p = super().lenient(data)
        if p.font not in config.SUB_FONTS:
            p = p.model_copy(update={"font": "anton"})
        return p


class LayoutPrefs(_P):
    cam_side: Literal["top", "bottom"] = "top"
    cam_height: int | None = Field(None, ge=25, le=45)  # None = Auto (each clip's natural cam height)


class EditingPrefs(_P):
    zooms: bool = True
    zoom_strength: Literal["normal", "tight"] = "normal"
    zoom_count: Literal["few", "normal", "lots"] = "normal"
    cuts: bool = True
    dead_time: float = Field(3.0, ge=1.5, le=6.0)
    popups: bool = True
    hook: bool = True


class Preferences(_P):
    subtitles: SubtitlePrefs = SubtitlePrefs()
    layout: LayoutPrefs = LayoutPrefs()
    editing: EditingPrefs = EditingPrefs()


def load_prefs(path: Path | None) -> Preferences:
    """Preferences from `path`; a missing or unreadable file gives the defaults, an invalid field its default."""
    if path is None:
        return Preferences()
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Preferences()
    if not isinstance(data, dict):
        return Preferences()
    return Preferences(subtitles=SubtitlePrefs.lenient(data.get("subtitles")),
                       layout=LayoutPrefs.lenient(data.get("layout")),
                       editing=EditingPrefs.lenient(data.get("editing")))


def current() -> Preferences:
    """The preferences set in the app now (FACTORY_PREFS); defaults when there are none."""
    return load_prefs(config.PREFS_FILE)


def snapshot(wd) -> Preferences:
    """Fix the current preferences for this VOD's clips (called when editing starts)."""
    from .paths import write_atomic
    p = current()
    write_atomic(wd.preferences, p.model_dump_json(indent=2))
    return p


class SubMetrics(NamedTuple):
    family: str
    ass_size: int
    max_chars: int
    max_words: int
    y: int  # bottom of the line (output pixels), inside the safe zone
    band: tuple[int, int]  # rows the line can cover: nothing else is drawn there


def sub_metrics(p: SubtitlePrefs) -> SubMetrics:
    """What the subtitle settings mean for the render; the defaults give today's constants."""
    font = config.SUB_FONTS[p.font]
    # 120 px at 100 %, or the font's own line height (its libass size) when that is taller (Poppins, Bangers).
    line_h = round(max(120, font.ass_size) * p.size / 100)
    y = min(max(p.y, config.SAFE_TOP_Y + line_h), config.SAFE_BOTTOM_Y - 10)
    return SubMetrics(family=font.family, ass_size=round(font.ass_size * p.size / 100),
                      max_chars=max(8, math.floor(font.max_chars * 100 / p.size)),
                      max_words=1 if p.mode == "one" else p.words, y=y, band=(y - line_h, y + 10))
