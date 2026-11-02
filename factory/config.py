"""Project-wide constants (global constraints: docs/2026-10-21-clip-factory-design.md)."""

import os
import platform
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

IS_WINDOWS = sys.platform == "win32"  # read at call time (config.IS_WINDOWS) so tests can patch it


def detect_wsl(environ: Mapping[str, str], release: str, platform: str) -> bool:
    """Linux under WSL, where the tools are Windows programs. FACTORY_WSL=0/1 overrides the detection
    (the Linux app sets 0: it runs Linux tools even inside WSL)."""
    if platform == "win32":
        return False
    if environ.get("FACTORY_WSL") in ("0", "1"):
        return environ["FACTORY_WSL"] == "1"
    return "WSL_DISTRO_NAME" in environ or "microsoft" in release.lower()


IS_WSL = detect_wsl(os.environ, platform.uname().release, sys.platform)  # read at call time, like IS_WINDOWS

PROJECT = Path(__file__).resolve().parent.parent
# FACTORY_HOME: parent of the per-VOD work cache; models stay bundled with the project.
WORK_ROOT = (Path(os.environ["FACTORY_HOME"]) if os.environ.get("FACTORY_HOME") else PROJECT) / "work"
MODELS_DIR = PROJECT / "models"
# The app's preferences file (docs/2026-11-02-preferences-design.md); None = defaults.
PREFS_FILE = Path(os.environ["FACTORY_PREFS"]) if os.environ.get("FACTORY_PREFS") else None
CLIPS_ROOT = Path(os.environ["FACTORY_CLIPS"]) if os.environ.get("FACTORY_CLIPS") else (
    Path.home() / "Videos" / "clips" if IS_WINDOWS else Path.home() / "clips")

# Path to TwitchDownloaderCLI.exe, from the TWITCH_DOWNLOADER env var. None when unset: chat.py refuses to
# run the downloader then, so the rest of the pipeline (offline transcription, layouts, render) still works.
TWITCH_DOWNLOADER = Path(os.environ["TWITCH_DOWNLOADER"]) if os.environ.get("TWITCH_DOWNLOADER") else None
TWITCH_AUDIO_QUALITY = "Audio"

CHAT_BOTS = {"wizebot", "streamelements", "nightbot", "moobot"}

MAX_CLIP_SECONDS = 90.0
MAX_MOMENT_SECONDS = 180.0  # raw window; cuts in the recipe bring the clip under MAX_CLIP_SECONDS
MAX_SPANS = 4  # i.e. at most 3 cuts
MIN_POPUP_SECONDS = 1.0  # shorter chat pop-ups cannot be read (and leave no room for their fades)

SRC_W, SRC_H = 1920, 1080  # layout coordinate space: every Box is in these source pixels
OUT_W, OUT_H, OUT_FPS = 1080, 1920, 30
VIDEO_ARGS = ["-c:v", "libx264", "-crf", "20", "-preset", "medium", "-pix_fmt", "yuv420p"]
AUDIO_ARGS = ["-c:a", "aac", "-b:a", "160k"]

# TikTok / Reels UI zones that must stay free of text (output pixels).
SAFE_BOTTOM_Y = 1480
SAFE_RIGHT_X, SAFE_RIGHT_Y = 940, 820
SAFE_LEFT_X = 40
SAFE_TOP_Y = 160

# Bundled fonts (factory/fonts, OFL or Apache 2.0), the same on every OS: Anton for hooks and default subtitles
# (SUB_FONTS: the subtitle fonts the streamer can choose), Liberation Sans (Arial's metrics) for chat bubbles.
FONTS_DIR = Path(os.environ["FACTORY_FONTS"]) if os.environ.get("FACTORY_FONTS") else (
    Path(__file__).resolve().parent / "fonts")
SUB_FONT = FONTS_DIR / "Anton-Regular.ttf"
SUB_FONT_NAME = "Anton"
SUB_SIZE = 104  # libass sizes by line height (1.73 em for Anton): 104 gives Impact-at-80 capitals
SUB_OUTLINE = 6
SUB_HIGHLIGHT = "#FFE000"
SUB_HIGHLIGHT_CONTENT = "#7FD4FF"  # highlight for the watched content's speech (cartoon, video), the streamer's stays yellow

class SubFont(NamedTuple):
    """A subtitle font: its file, the family name libass matches, its size (Anton's look at 104) and how many
    characters a line holds at 100 %."""
    file: Path
    family: str
    ass_size: int
    max_chars: int
    line_em: float  # libass's line height in em (OS/2 win ascent + descent): turns ass_size into a font size


SUB_FONTS: dict[str, SubFont] = {
    "anton": SubFont(SUB_FONT, SUB_FONT_NAME, SUB_SIZE, 22, 1.7334),
    # Sized so capitals are as tall as Anton's at 104 (tests/test_fonts.py checks the calibration).
    "bebas": SubFont(FONTS_DIR / "BebasNeue-Regular.ttf", "Bebas Neue", 98, 21, 1.3),
    "montserrat": SubFont(FONTS_DIR / "Montserrat-Black.ttf", "Montserrat Black", 114, 11, 1.562),
    "poppins": SubFont(FONTS_DIR / "Poppins-ExtraBold.ttf", "Poppins ExtraBold", 128, 12, 1.762),
    "bangers": SubFont(FONTS_DIR / "Bangers-Regular.ttf", "Bangers", 123, 21, 1.757),
    "luckiest": SubFont(FONTS_DIR / "LuckiestGuy-Regular.ttf", "Luckiest Guy", 88, 14, 1.2256),
}
SUB_POS = (500, 820)  # bottom of the line: its middle sits at 60 % of the height from the bottom
# Band the subtitle line can cover (text is bottom-anchored at SUB_POS): nothing else may be drawn there.
SUB_BAND = (SUB_POS[1] - 120, SUB_POS[1] + 10)

BUBBLE_FONT = FONTS_DIR / "LiberationSans-Bold.ttf"
BUBBLE_FONT_REGULAR = FONTS_DIR / "LiberationSans-Regular.ttf"

CUT_FADE = 0.03
POPUP_FADE = 0.08

# Hook box (the title shown at the start of a clip).
HOOK_SIZE = 72
HOOK_LINE_SPACING = 1.15  # line height as a multiple of HOOK_SIZE
HOOK_PAD_X = 60  # total horizontal padding of the box
HOOK_PAD_Y = 40  # total vertical padding of the box
HOOK_RADIUS = 22
HOOK_BG = (0, 0, 0, 179)
HOOK_MAX_W = SAFE_RIGHT_X - SAFE_LEFT_X

# Words TikTok penalises, per VOD language; always censored in subtitles (first letter kept). The
# subtitle-checker agent censors anything else sensitive in context. Matched on the whole lowercased word
# without punctuation.
CENSOR_PATTERNS = {
    "fr": [
        r"viol(s|er|é|ée|és|ées|ait|aient|eur|eurs|euse|euses)?",
        r"suicid\w*", r"p[ée]do(phile|philes|philie|s)?", r"nazi\w*", r"porno?\w*", r"terroris\w*", r"cocaïne",
    ],
    "en": [
        r"rap(e|ed|es|ing|ist|ists)", r"suicid\w*", r"pa?edo(phile|philes|philia|philiac|s)?", r"nazi\w*", r"porno?\w*", r"terroris\w*",
        r"cocaine",
    ],
}
