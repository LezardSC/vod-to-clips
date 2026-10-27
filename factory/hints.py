"""Cheap signal hints that point the selection agent at likely moments."""

import re
from dataclasses import dataclass
from typing import Literal

import numpy as np

from .chat import ChatMessage

LAUGH_RE = re.compile(r"(?i)\b(a?h(a|ah){2,}h*|mdr+|ptdr+|xd+|lol|kekw|lul|omegalul)\b|😂|🤣|💀")
BURST_WINDOW = 10.0
BURST_Z = 2.0
LAUGH_MIN = 2
LOUD_PERCENTILE = 97
VOICE_ACTIVE_DB = -40.0
VOICE_SOLO_MIN_S = 8.0
VOICE_SOLO_MAX_DIFF_DB = 3.0
MERGE_S = 5.0

Kind = Literal["chat_burst", "chat_laugh", "loud", "voice_solo"]


@dataclass
class Hint:
    t: float
    kind: Kind
    score: float


def _chat_burst(chat: list[ChatMessage], duration: float) -> list[Hint]:
    n = max(1, int(np.ceil(duration / BURST_WINDOW)))
    counts = np.zeros(n)
    for m in chat:
        counts[min(n - 1, int(m.t // BURST_WINDOW))] += 1
    std = counts.std()
    if std == 0:
        return []
    z = (counts - counts.mean()) / std
    return [Hint((i + 0.5) * BURST_WINDOW, "chat_burst", float(z[i])) for i in np.flatnonzero(z >= BURST_Z)]


def _chat_laugh(chat: list[ChatMessage]) -> list[Hint]:
    times = sorted(m.t for m in chat if LAUGH_RE.search(m.body))
    out = []
    for i, t in enumerate(times):
        count = sum(1 for u in times[i:] if u <= t + BURST_WINDOW)
        if count >= LAUGH_MIN:
            out.append(Hint(t, "chat_laugh", float(count)))
    return out


def _loud(db: np.ndarray, hop: float) -> list[Hint]:
    per = max(1, int(round(1.0 / hop)))
    n = len(db) // per
    if n == 0:
        return []
    win = db[: n * per].reshape(n, per).max(axis=1)
    thr = np.percentile(win, LOUD_PERCENTILE)
    return [Hint(i * per * hop + 0.5, "loud", float(win[i] - thr)) for i in np.flatnonzero(win > thr)]


def _voice_solo(mix: np.ndarray, voice: np.ndarray, hop: float) -> list[Hint]:
    n = min(len(mix), len(voice))
    solo = (voice[:n] > VOICE_ACTIVE_DB) & ((mix[:n] - voice[:n]) < VOICE_SOLO_MAX_DIFF_DB)
    out, start = [], None
    for i, s in enumerate(np.append(solo, False)):
        if s and start is None:
            start = i
        elif not s and start is not None:
            length = (i - start) * hop
            if length >= VOICE_SOLO_MIN_S:
                out.append(Hint((start + i) / 2 * hop, "voice_solo", length))
            start = None
    return out


def _merge(hints: list[Hint]) -> list[Hint]:
    out: list[Hint] = []
    last: dict[str, Hint] = {}
    for h in sorted(hints, key=lambda h: h.t):
        prev = last.get(h.kind)
        if prev and h.t - prev.t < MERGE_S:
            prev.score = max(prev.score, h.score)
            continue
        out.append(h)
        last[h.kind] = h
    return out


def compute(loud_db: np.ndarray, hop: float, chat: list[ChatMessage] | None,
            voice_db: np.ndarray | None) -> list[Hint]:
    duration = len(loud_db) * hop
    hints = _loud(loud_db, hop)
    if chat:
        hints += _chat_burst(chat, duration) + _chat_laugh(chat)
    if voice_db is not None:
        hints += _voice_solo(loud_db, voice_db, hop)
    return _merge(hints)
