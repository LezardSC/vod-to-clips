"""Word-by-word karaoke subtitles (ASS): the streamer's voice and the content's, each with its own highlight."""

import re
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Literal, NamedTuple

from . import config
from .geometry import out_time
from .lang import tr
from .prefs import SubtitlePrefs, sub_metrics
from .schemas import Span, SpeakerSpan, SubtitleEdits
from .transcript import Segment, Word, load as load_transcript

MAX_WORDS = 3
MAX_CHARS = 22
MAX_GAP = 1.2
MATCH_TOL = 0.05


class _Cue(NamedTuple):
    """A subtitle word with output-timeline times."""
    start: float
    end: float
    text: str
    streamer: bool


@lru_cache(maxsize=None)
def _pil_font(key: str, ass_size: int):
    """The Pillow font drawn like libass draws `ass_size` (libass sizes by OS/2 win ascent + descent, not by em)."""
    from PIL import ImageFont
    font = config.SUB_FONTS[key]
    return ImageFont.truetype(str(font.file), round(ass_size / font.line_em))


def line_width(key: str, ass_size: int, text: str) -> float:
    """Width in output pixels of `text` in subtitle font `key` at libass size `ass_size` (outline excluded)."""
    return _pil_font(key, ass_size).getlength(text)


def _fit_tag(key: str, ass_size: int, text: str, y: int) -> str:
    """`\\fscx..\\fscy..` shrinking a line too wide for the screen (a long word in a wide font at a big size),
    or "" when it fits. Below the top of TikTok's buttons the line must also stay left of them."""
    x = config.SUB_POS[0]
    half = x - config.SAFE_LEFT_X
    if y > config.SAFE_RIGHT_Y:
        half = min(half, config.SAFE_RIGHT_X - x)
    width = line_width(key, ass_size, text) + 2 * config.SUB_OUTLINE
    if width <= 2 * half:
        return ""
    pct = int(2 * half * 100 // width)
    return f"\\fscx{pct}\\fscy{pct}"


def _ass_color(hex_rgb: str) -> str:
    r, g, b = hex_rgb[1:3], hex_rgb[3:5], hex_rgb[5:7]
    return f"&H00{b}{g}{r}&".upper()


def _ts(t: float) -> str:
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _is_streamer(w: Word, speakers: list[SpeakerSpan], edits: SubtitleEdits | None = None) -> bool:
    """The streamer's voice? A hand-set voice on the word wins over the moment's speaker labels."""
    if edits:
        hand = next((v.voice for v in edits.voice if abs(v.at - w.start) <= MATCH_TOL), None)
        if hand is not None:
            return hand == "streamer"
    if not speakers:
        return True
    mid = (w.start + w.end) / 2
    covering = [s for s in speakers if s.start <= mid <= s.end]
    # Words outside every label (window widened after selection) are the streamer's by default.
    return not covering or any(s.speaker == "streamer" for s in covering)


def _lines(words: list[_Cue], max_words: int = MAX_WORDS, max_chars: int = MAX_CHARS) -> list[list[_Cue]]:
    lines, cur = [], []
    for w in words:
        text = " ".join(x.text for x in cur + [w])
        if cur and (len(cur) >= max_words or len(text) > max_chars or w.start - cur[-1].end > MAX_GAP
                    or w.streamer != cur[-1].streamer):
            lines.append(cur)
            cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def glue_elisions(words: list[Word]) -> list[Word]:
    """One cue per written word: Whisper's " j" + "'ai" (and "peut" + "-être", "80" + "%") and an elided "l'" before
    its word never end up on two subtitle lines, which reads badly when followed word by word."""
    out: list[Word] = []
    for w in words:
        if out and _glues(out[-1].word, w.word):
            prev = out[-1]
            out[-1] = replace(prev, word=_glue(prev.word, w.word), end=w.end)
        else:
            out.append(w)
    return out


def _glues(prev: str, nxt: str) -> bool:
    return not nxt[:1].isspace() or bool(re.search(r"['’]\s*$", prev))


def _glue(prev: str, nxt: str) -> str:
    return prev + nxt.lstrip() if nxt[:1].isspace() else prev + nxt


def censor_word(text: str) -> str:
    """In every run of letters, the first letter kept and the others starred ("l'enculé": the elided "l" alone would
    change nothing); spaces and punctuation kept."""
    return re.sub(r"\w+", lambda m: m[0][0] + "*" * (len(m[0]) - 1), text)


def word_at(words: list[Word], at: float) -> int | None:
    """The index of the word starting nearest `at`, within MATCH_TOL (tokens of a word can start closer than that)."""
    i = min(range(len(words)), key=lambda n: abs(words[n].start - at), default=None)
    return i if i is not None and abs(words[i].start - at) <= MATCH_TOL else None


@lru_cache(maxsize=None)
def _censor_re(language: str) -> re.Pattern:
    return re.compile("|".join(f"(?:{p})" for p in config.CENSOR_PATTERNS[language]))


def _sensitive(text: str, language: str) -> bool:
    return bool(_censor_re(language).fullmatch(re.sub(r"[^\w]", "", text.lower())))


def apply_edits(words: list[Word], edits: SubtitleEdits | None, *, language: str) -> list[Word]:
    """Apply the subtitle-checker's fixes and censoring, then the automatic censoring list of the VOD's language."""
    out = list(words)

    def find(at: float) -> int:
        i = word_at(out, at)
        if i is None:
            raise ValueError(tr(f"aucun mot ne commence à {at:.2f} s", f"no word starts at {at:.2f} s"))
        return i

    if edits:
        for f in edits.fixes:
            i = find(f.at)
            out[i] = replace(out[i], word=" " + f.text.strip())
        for at in edits.censor:
            i = find(at)
            out[i] = replace(out[i], word=censor_word(out[i].word))
        dropped = {find(at) for at in edits.drop}
        kept: list[Word] = []
        for i, w in enumerate(out):
            if i not in dropped:
                kept.append(w)
            elif kept:  # the previous word (usually the fix) covers the dropped one's time
                kept[-1] = replace(kept[-1], end=w.end)
        out = kept
    return [replace(w, word=censor_word(w.word)) if _sensitive(w.word, language) else w for w in out]


CueState = Literal["plain", "fixed", "censored", "auto", "dropped"]
_STATE_RANK = {"plain": 0, "fixed": 1, "auto": 2, "censored": 3}


@dataclass(frozen=True)
class Cue:
    """One subtitle cue as the app lists it: what Whisper heard, what the clip shows, and how it was edited."""
    ats: tuple[float, ...]  # starts of the transcript words behind it (the first one is its key)
    text: str
    whisper: str
    state: CueState  # "auto": censored only by the automatic list; "dropped": removed from the clip
    streamer: bool  # edited by hand (any of `ats` is in `edits.streamer`)
    voice: Literal["streamer", "content"] = "streamer"  # whose highlight it gets (hand-set voice, else the labels)


@dataclass
class _CueDraft:
    """A cue being built: its text keeps its leading space, which gluing the next word reads."""
    ats: list[float]
    text: str
    whisper: str
    state: CueState
    streamer: bool


def subtitle_cues(words: list[Word], edits: SubtitleEdits | None, *, language: str,
                  speakers: list[SpeakerSpan] | None = None) -> list[Cue]:
    """The cues of `glue_elisions(apply_edits(words, ...))` in the same order, plus the dropped words.

    `speakers` (via `speakers_for`) gives each cue its `voice`, the hand-set one first."""
    def find(at: float) -> int:
        i = word_at(words, at)
        if i is None:
            raise ValueError(tr(f"aucun mot ne commence à {at:.2f} s", f"no word starts at {at:.2f} s"))
        return i

    fixes: dict[int, str] = {}
    censored: set[int] = set()
    dropped: set[int] = set()
    marked: set[int] = set()
    if edits:
        for f in edits.fixes:
            fixes[find(f.at)] = " " + f.text.strip()
        censored = {find(at) for at in edits.censor}
        dropped = {find(at) for at in edits.drop}
        # The hand-edit marker is advisory: a mark whose word is no longer shown (trimmed away) is ignored.
        marked = {i for i in (word_at(words, at) for at in edits.streamer) if i is not None}

    drafts: list[_CueDraft] = []
    last: _CueDraft | None = None  # the last kept cue: a dropped word never takes part in gluing
    for i, w in enumerate(words):
        if i in dropped:
            drafts.append(_CueDraft([w.start], w.word, w.word, "dropped", i in marked))
            continue
        text, state = fixes.get(i, w.word), "fixed" if i in fixes else "plain"
        if i in censored:
            text, state = censor_word(text), "censored"
        elif _sensitive(text, language):
            text, state = censor_word(text), "auto"
        if last is not None and _glues(last.text, text):
            last.ats.append(w.start)
            last.text = _glue(last.text, text)
            last.whisper = _glue(last.whisper, w.word)
            last.state = max(last.state, state, key=_STATE_RANK.__getitem__)
            last.streamer = last.streamer or i in marked
        else:
            last = _CueDraft([w.start], text, w.word, state, i in marked)
            drafts.append(last)
    by_start = {w.start: w for w in words}
    return [Cue(tuple(d.ats), d.text.strip(), d.whisper.strip(), d.state, d.streamer,
                "streamer" if _is_streamer(by_start[d.ats[0]], speakers or [], edits) else "content")
            for d in drafts]


def speakers_for(wd, speakers: list[SpeakerSpan]) -> list[SpeakerSpan]:
    """With a separate mic track the transcript is streamer-only: labels are irrelevant."""
    return [] if wd.meta("transcribe").get("source") == "voice" else speakers


def shown_words(words: list[Word], spans: list[Span]) -> list[Word]:
    """The transcript words that end up as subtitles in the clip: everything said inside the kept spans.

    The content's speech is subtitled too (a clip that opens on the cartoon must not start without subtitles);
    `write_ass` tells the two voices apart by highlight colour."""
    return [w for w in words if out_time(w.start, spans) is not None]


def clip_segments(wd, spans: list[Span], segments: list[Segment] | None = None) -> list[list[Word]]:
    """The words a clip shows as subtitles, grouped by transcript segment (empty segments left out).

    Pass `segments` when the transcript is already loaded, to avoid parsing it again."""
    if segments is None:
        segments = load_transcript(wd.transcript)
    shown = [shown_words(seg.words, spans) for seg in segments]
    return [ws for ws in shown if ws]


def clip_words(wd, spans: list[Span], segments: list[Segment] | None = None) -> list[Word]:
    """The words a clip shows as subtitles, in order (single source for `subs`, `check subs` and the render)."""
    return [w for ws in clip_segments(wd, spans, segments) for w in ws]


# The style's margins are unused: every line carries its own \pos.
HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{font},{size},{text},{text},&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,{outline},0,2,40,180,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def write_ass(shown: list[Word], spans: list[Span], out: Path, edits: SubtitleEdits | None = None,
              speakers: list[SpeakerSpan] | None = None, *, language: str,
              prefs: SubtitlePrefs = SubtitlePrefs()) -> Path:
    """Write the karaoke subtitles for words already filtered with `shown_words` / `clip_words`.

    `speakers` (the moment's labels, via `speakers_for`) picks the highlight: the streamer's colour, or the
    content's for words labelled `content`. `prefs` (the VOD's preferences) sets the font, size, position,
    grouping and colours; without highlight there is one event per line and the content's words keep their
    colour, so the two voices stay apart."""
    mapped = []
    for w in glue_elisions(apply_edits(shown, edits, language=language)):
        a, b = out_time(w.start, spans), out_time(w.end, spans)
        mapped.append(_Cue(a, b if b is not None else a + (w.end - w.start), w.word.strip(),
                           _is_streamer(w, speakers or [], edits)))
    m = sub_metrics(prefs)
    hl_streamer = _ass_color(prefs.highlight_color)
    hl_content = _ass_color(prefs.content_color)
    reset = _ass_color(prefs.text_color)
    x, y = config.SUB_POS[0], m.y
    events = []

    fit = ""

    def event(start: float, stop: float, text: str) -> None:
        events.append(f"Dialogue: 0,{_ts(start)},{_ts(max(stop, start + 0.05))},Sub,,0,0,0,,"
                      f"{{\\an2\\pos({x},{y}){fit}}}{text}")

    for line in _lines(mapped, m.max_words, m.max_chars):
        fit = _fit_tag(prefs.font, m.ass_size, " ".join(c.text for c in line), y)
        if not prefs.highlight:
            text = " ".join(c.text for c in line)
            if not line[0].streamer:  # a line never mixes the two voices (_lines splits on a change)
                text = f"{{\\c{hl_content}}}{text}{{\\c{reset}}}"
            event(line[0].start, line[-1].end, text)
            continue
        for i, (start, end, _, streamer) in enumerate(line):
            stop = line[i + 1].start if i + 1 < len(line) else end
            hl = hl_streamer if streamer else hl_content
            event(start, stop, " ".join(f"{{\\c{hl}}}{c.text}{{\\c{reset}}}" if j == i else c.text
                                        for j, c in enumerate(line)))
    body = HEADER.format(w=config.OUT_W, h=config.OUT_H, font=m.family, size=m.ass_size,
                         outline=config.SUB_OUTLINE, text=reset.rstrip("&"))
    out.write_text(body + "\n".join(events) + "\n", encoding="utf-8")
    return out
