"""Which parts of the VOD are transcribed, and transcribing the parts a moment needs.

The streamer may prepare only part of a VOD. The `transcribe` step meta then records the transcribed
`intervals` (VOD seconds); they only ever grow. Growing transcribes just the missing pieces and merges their
words in: the words already there are never redone, because saved subtitle edits and `retranscribe` patches
point at them."""

import json
from pathlib import Path
from typing import Callable

from .media import VodInfo
from .paths import WorkDir, write_atomic

Interval = tuple[float, float]
# Each missing piece is decoded with this much audio on both sides, so a word cut at the seam is heard whole;
# only the words that start inside the piece are kept.
SEAM = 3.0


def normalize(intervals: list[Interval], gap: float = 0.0) -> list[Interval]:
    """Sorted, with overlapping or touching intervals (or ones at most `gap` apart) merged. Coverage keeps
    `gap` at 0: a hole of a fraction of a second can still hold a word."""
    out: list[Interval] = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1] + gap:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def missing(covered: list[Interval], start: float, end: float) -> list[Interval]:
    """The parts of [start, end] that `covered` leaves out."""
    gaps, at = [], start
    for a, b in normalize(covered):
        if b <= at:
            continue
        if a >= end:
            break
        if a > at:
            gaps.append((at, a))
        at = max(at, b)
    if at < end:
        gaps.append((at, end))
    return gaps


def _duration(wd: WorkDir) -> float:
    return VodInfo.load(wd.info).duration


def covered(wd: WorkDir) -> list[Interval]:
    """The transcribed intervals; the whole VOD for work dirs transcribed before intervals were recorded."""
    if not wd.is_done("transcribe"):
        return []
    intervals = wd.meta("transcribe").get("intervals")
    if intervals is None:
        return [(0.0, _duration(wd))]
    return [(float(a), float(b)) for a, b in intervals]


def is_covered(wd: WorkDir, start: float, end: float) -> bool:
    if wd.is_done("transcribe") and "intervals" not in wd.meta("transcribe"):
        return True  # transcribed before intervals were recorded: the whole VOD
    return not missing(covered(wd), start, end)


def words_inside(seg: dict, start: float, end: float | None, drop=lambda w: False) -> dict | None:
    """`seg` with only its words that start inside [start, end) (and are not dropped), or None if none is left."""
    words = [w for w in seg.get("words", []) if start <= w["start"] and (end is None or w["start"] < end)
             and not drop(w)]
    if not words:
        return None
    return {**seg, "start": words[0]["start"], "end": words[-1]["end"],
            "text": "".join(w["word"] for w in words).strip(), "words": words}


def _overlap(a: dict, b: dict) -> float:
    return min(a["end"], b["end"]) - max(a["start"], b["start"])


def merge_piece(segments: list[dict], new: list[dict], start: float, end: float) -> list[dict]:
    """`segments` plus the words of `new` that start inside [start, end), sorted by time. A new word that mostly
    overlaps a word already there is the same word heard by both passes (timestamps shift a little between
    passes at a seam): it is dropped."""
    near = [w for s in segments for w in s.get("words", []) if w["end"] > start - SEAM and w["start"] < end + SEAM]

    def known(w: dict) -> bool:
        return any(_overlap(w, o) > (w["end"] - w["start"]) / 2 for o in near)

    kept = [s for s in (words_inside(seg, start, end, known) for seg in new) if s]
    return sorted(segments + kept, key=lambda s: s["start"])


Transcriber = Callable[[Path, float, float, str], list[dict]]


def cover(wd: WorkDir, start: float, end: float, transcriber: Transcriber | None = None) -> list[Interval]:
    """Transcribe the parts of [start, end] not transcribed yet and merge them in; returns those parts."""
    if not wd.is_done("transcribe"):  # prepare has not transcribed this VOD: there is nothing to grow yet
        return []
    if transcriber is None:
        from .transcribe import transcribe_window as transcriber
    duration = _duration(wd)
    have = covered(wd)
    pieces = missing(have, max(0.0, start), min(duration, end))
    if not pieces:
        return []
    meta = wd.meta("transcribe")
    language = wd.language()
    data = json.loads(wd.transcript.read_text(encoding="utf-8"))
    for a, b in pieces:
        new = transcriber(wd.audio_speech, max(0.0, a - SEAM), min(duration, b + SEAM), language)
        data["segments"] = merge_piece(data["segments"], new, a, b)
    write_atomic(wd.transcript, json.dumps(data, ensure_ascii=False))
    meta = {k: v for k, v in meta.items() if k != "done"}
    meta["intervals"] = [list(iv) for iv in normalize(have + pieces)]
    wd.mark_done("transcribe", **meta)
    return pieces
