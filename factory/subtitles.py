"""Word-by-word karaoke subtitles (ASS): the streamer's voice and the content's, each with its own highlight."""

import re
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from . import config
from .geometry import out_time
from .lang import tr
from .schemas import Moment, Span, SpeakerSpan, SubtitleEdits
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


def _ass_color(hex_rgb: str) -> str:
    r, g, b = hex_rgb[1:3], hex_rgb[3:5], hex_rgb[5:7]
    return f"&H00{b}{g}{r}&".upper()


def _ts(t: float) -> str:
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _is_streamer(w: Word, speakers: list[SpeakerSpan]) -> bool:
    if not speakers:
        return True
    mid = (w.start + w.end) / 2
    covering = [s for s in speakers if s.start <= mid <= s.end]
    # Words outside every label (window widened after selection) are the streamer's by default.
    return not covering or any(s.speaker == "streamer" for s in covering)


def _lines(words: list[_Cue]) -> list[list[_Cue]]:
    lines, cur = [], []
    for w in words:
        text = " ".join(x.text for x in cur + [w])
        if cur and (len(cur) >= MAX_WORDS or len(text) > MAX_CHARS or w.start - cur[-1].end > MAX_GAP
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
        if out and (not w.word[:1].isspace() or re.search(r"['’]\s*$", out[-1].word)):
            prev = out[-1]
            out[-1] = replace(prev, word=prev.word + w.word.lstrip() if w.word[:1].isspace() else prev.word + w.word,
                              end=w.end)
        else:
            out.append(w)
    return out


def censor_word(text: str) -> str:
    """First letter kept, other letters starred, surrounding spaces and punctuation kept."""
    m = re.search(r"\w+", text)
    if not m:
        return text
    core = m.group()
    return text[:m.start()] + core[0] + "*" * (len(core) - 1) + text[m.end():]


@lru_cache(maxsize=None)
def _censor_re(language: str) -> re.Pattern:
    return re.compile("|".join(f"(?:{p})" for p in config.CENSOR_PATTERNS[language]))


def _sensitive(text: str, language: str) -> bool:
    return bool(_censor_re(language).fullmatch(re.sub(r"[^\w]", "", text.lower())))


def apply_edits(words: list[Word], edits: SubtitleEdits | None, *, language: str) -> list[Word]:
    """Apply the subtitle-checker's fixes and censoring, then the automatic censoring list of the VOD's language."""
    out = list(words)

    def find(at: float) -> int:
        for i, w in enumerate(out):
            if abs(w.start - at) <= MATCH_TOL:
                return i
        raise ValueError(tr(f"aucun mot ne commence à {at:.2f} s", f"no word starts at {at:.2f} s"))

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


def speakers_for(wd, speakers: list[SpeakerSpan]) -> list[SpeakerSpan]:
    """With a separate mic track the transcript is streamer-only: labels are irrelevant."""
    return [] if wd.meta("transcribe").get("source") == "voice" else speakers


def shown_words(words: list[Word], spans: list[Span]) -> list[Word]:
    """The transcript words that end up as subtitles in the clip: everything said inside the kept spans.

    The content's speech is subtitled too (a clip that opens on the cartoon must not start without subtitles);
    `write_ass` tells the two voices apart by highlight colour."""
    return [w for w in words if out_time(w.start, spans) is not None]


def clip_segments(wd, moment: Moment, spans: list[Span], segments: list[Segment] | None = None) -> list[list[Word]]:
    """The words a clip shows as subtitles, grouped by transcript segment (empty segments left out).

    Pass `segments` when the transcript is already loaded, to avoid parsing it again."""
    if segments is None:
        segments = load_transcript(wd.transcript)
    shown = [shown_words(seg.words, spans) for seg in segments]
    return [ws for ws in shown if ws]


def clip_words(wd, moment: Moment, spans: list[Span], segments: list[Segment] | None = None) -> list[Word]:
    """The words a clip shows as subtitles, in order (single source for `subs`, `check subs` and the render)."""
    return [w for ws in clip_segments(wd, moment, spans, segments) for w in ws]


# The style's margins are unused: every line carries its own \pos.
HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,{outline},0,2,40,180,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def build_ass(words: list[Word], speakers: list[SpeakerSpan], spans: list[Span], out: Path,
              edits: SubtitleEdits | None = None, *, language: str) -> Path:
    return write_ass(shown_words(words, spans), spans, out, edits, speakers, language=language)


def write_ass(shown: list[Word], spans: list[Span], out: Path, edits: SubtitleEdits | None = None,
              speakers: list[SpeakerSpan] | None = None, *, language: str) -> Path:
    """Write the karaoke subtitles for words already filtered with `shown_words` / `clip_words`.

    `speakers` (the moment's labels, via `speakers_for`) picks the highlight: the streamer's colour, or the
    content's for words labelled `content`."""
    mapped = []
    for w in glue_elisions(apply_edits(shown, edits, language=language)):
        a, b = out_time(w.start, spans), out_time(w.end, spans)
        mapped.append(_Cue(a, b if b is not None else a + (w.end - w.start), w.word.strip(),
                           _is_streamer(w, speakers or [])))
    hl_streamer = _ass_color(config.SUB_HIGHLIGHT)
    hl_content = _ass_color(config.SUB_HIGHLIGHT_CONTENT)
    x, y = config.SUB_POS
    events = []
    for line in _lines(mapped):
        for i, (start, end, _, streamer) in enumerate(line):
            stop = line[i + 1].start if i + 1 < len(line) else end
            hl = hl_streamer if streamer else hl_content
            text = " ".join(f"{{\\c{hl}}}{c.text}{{\\c&H00FFFFFF&}}" if j == i else c.text
                            for j, c in enumerate(line))
            events.append(f"Dialogue: 0,{_ts(start)},{_ts(max(stop, start + 0.05))},Sub,,0,0,0,,"
                          f"{{\\an2\\pos({x},{y})}}{text}")
    body = HEADER.format(w=config.OUT_W, h=config.OUT_H, font=config.SUB_FONT_NAME, size=config.SUB_SIZE,
                         outline=config.SUB_OUTLINE)
    out.write_text(body + "\n".join(events) + "\n", encoding="utf-8")
    return out
