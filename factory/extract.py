"""Frame-accurate, re-encoded extraction of a moment (with margin) from the VOD."""

import json
from pathlib import Path

from .media import ffmpeg


MARGIN = 5.0  # seconds kept around the requested window


def extract(vod: Path, start: float, end: float, out: Path, margin: float = MARGIN) -> tuple[Path, float]:
    s = max(0.0, start - margin)
    dur = end + margin - s
    ffmpeg("-ss", f"{s:.3f}", "-i", vod, "-t", f"{dur:.3f}",
           "-map", "0:v:0", "-map", "0:a:0", "-c:v", "libx264", "-crf", "16", "-preset", "veryfast",
           "-c:a", "aac", "-b:a", "192k", out)
    out.with_suffix(".json").write_text(json.dumps({"extract_start": s, "end": end}))
    return out, s
