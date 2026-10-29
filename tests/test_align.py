import numpy as np
from scipy.io import wavfile

from factory.align import find_offset

RATE = 8000


def bursty_noise(seconds: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    sig = rng.standard_normal(n)
    env = np.repeat(rng.uniform(0.05, 1.0, int(seconds * 4)), RATE // 4)[:n]
    return (sig * env * 0.3).astype(np.float32)


def write(path, sig):
    wavfile.write(path, RATE, (np.clip(sig, -1, 1) * 32767).astype(np.int16))
    return path


def test_find_offset_recovers_shift(tmp_path):
    twitch = bursty_noise(300, seed=1)
    local = twitch[100 * RATE:250 * RATE] + bursty_noise(150, seed=2) * 0.05
    r = find_offset(write(tmp_path / "l.wav", local), write(tmp_path / "t.wav", twitch))
    assert r.ok
    assert abs(r.offset - 100.0) < 0.05


def test_find_offset_zero_shift(tmp_path):
    twitch = bursty_noise(120, seed=3)
    r = find_offset(write(tmp_path / "l.wav", twitch[: 110 * RATE]), write(tmp_path / "t.wav", twitch))
    assert r.ok and abs(r.offset) < 0.05


def test_find_offset_unrelated_audio_not_ok(tmp_path):
    r = find_offset(write(tmp_path / "a.wav", bursty_noise(120, 4)), write(tmp_path / "b.wav", bursty_noise(200, 5)))
    assert not r.ok


def test_find_offset_confidence_stays_finite(tmp_path, monkeypatch):
    import json

    from factory import align
    monkeypatch.setattr(align, "correlate", lambda a, b, **kw: np.eye(1, 1000, 500)[0])  # a lone peak
    r = find_offset(write(tmp_path / "l.wav", bursty_noise(5, 6)), write(tmp_path / "t.wav", bursty_noise(5, 7)))
    assert r.ok and r.confidence == align.MAX_CONFIDENCE
    json.dumps(r.confidence, allow_nan=False)
