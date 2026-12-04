"""Agent-readable timeline: transcript, loudness, chat and hints in 30 s windows."""

from pathlib import Path

import numpy as np

from .chat import ChatMessage
from .hints import LAUGH_RE, Hint
from .transcript import Segment


def fmt(t: float) -> str:
    s = int(t)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _window(start: float, end: float, segments: list[Segment], loud_db: np.ndarray, hop: float,
            chat: list[ChatMessage], hints: list[Hint]) -> str | None:
    seg = [s for s in segments if start <= s.start < end]
    msgs = [m for m in chat if start <= m.t < end]
    hs = sorted({h.kind for h in hints if start <= h.t < end})
    if not (seg or msgs or hs):
        return None
    lo, hi = int(start / hop), max(int(start / hop) + 1, int(end / hop))
    peak = float(np.max(loud_db[lo:hi])) if lo < len(loud_db) else float("nan")
    laughs = sum(1 for m in msgs if LAUGH_RE.search(m.body))
    head = f"## [{fmt(start)}–{fmt(end)}] loud max {peak:.0f} dB | chat {len(msgs)} msgs ({laughs} laugh)"
    if hs:
        head += " | hints: " + ", ".join(hs)
    lines = [head]
    if seg:
        lines.append("transcript: " + " ".join(f"[{fmt(s.start)}] {s.text}" for s in seg))
    if msgs:
        lines.append("chat: " + " | ".join(
            f"[{fmt(m.t)}] {'(streamer) ' if m.is_streamer else ''}{m.display}: {m.body}" for m in msgs))
    return "\n".join(lines)


def write_chunks(out_dir: Path, segments: list[Segment], loud_db: np.ndarray, hop: float,
                 chat: list[ChatMessage], hints: list[Hint], chunk_minutes: int = 20,
                 overlap_minutes: int = 1, window_s: int = 30, start: float = 0.0,
                 end: float | None = None) -> list[Path]:
    """Chunks of [start, end] (the whole VOD by default): the selector only sees that part."""
    out_dir = Path(out_dir)
    for old in out_dir.glob("chunk_*.md"):
        old.unlink()
    first, last = start, min(len(loud_db) * hop, end if end is not None else len(loud_db) * hop)
    size, overlap = chunk_minutes * 60, overlap_minutes * 60
    paths = []
    for i in range(int(np.ceil((last - first) / size))):
        start = max(first, first + i * size - overlap)
        end = min(last, first + (i + 1) * size)
        parts = [f"# Chunk {i + 1:02d} — {fmt(start)} → {fmt(end)}"]
        t = start
        while t < end:
            w = _window(t, min(t + window_s, end), segments, loud_db, hop, chat, hints)
            if w:
                parts.append(w)
            t += window_s
        p = out_dir / f"chunk_{i + 1:02d}.md"
        p.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
        paths.append(p)
    return paths
