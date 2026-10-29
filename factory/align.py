"""Find the offset between the local VOD file and the Twitch VOD by audio cross-correlation."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.signal import correlate

from .media import ffmpeg

ENV_RATE = 100  # envelope samples per second
MIN_CONFIDENCE = 1.5
MAX_CONFIDENCE = 1000.0  # no second peak at all: a finite stand-in for infinity, which JSON cannot hold


@dataclass
class AlignResult:
    offset: float  # twitch_time - local_time
    confidence: float
    ok: bool


def _pcm8k(path: Path) -> np.ndarray:
    raw = ffmpeg("-i", path, "-map", "0:a:0", "-ac", "1", "-ar", "8000", "-f", "s16le", "-", capture=True)
    return np.frombuffer(raw, dtype=np.int16)


def _onset_envelope(pcm: np.ndarray) -> np.ndarray:
    hop = 8000 // ENV_RATE
    n = len(pcm) // hop
    frames = pcm[: n * hop].astype(np.float32).reshape(n, hop)
    energy = np.log10(np.mean(frames * frames, axis=1) + 1.0)
    onset = np.maximum(np.diff(energy, prepend=energy[:1]), 0.0)
    return (onset - onset.mean()) / (onset.std() + 1e-9)


def find_offset(local_wav: Path, twitch_audio: Path) -> AlignResult:
    loc = _onset_envelope(_pcm8k(local_wav))
    tw = _onset_envelope(_pcm8k(twitch_audio))
    # corr[k] pairs tw[i + lag] with loc[i]; lag = k - (len(loc) - 1)
    corr = correlate(tw, loc, mode="full", method="fft")
    k = int(np.argmax(corr))
    peak = corr[k]
    guard = 2 * ENV_RATE
    rest = np.concatenate([corr[: max(0, k - guard)], corr[k + guard + 1:]])
    second = float(rest.max()) if rest.size else 0.0
    confidence = min(float(peak / second), MAX_CONFIDENCE) if second > 0 else MAX_CONFIDENCE
    lag = k - (len(loc) - 1)
    return AlignResult(offset=lag / ENV_RATE, confidence=confidence, ok=confidence >= MIN_CONFIDENCE)
