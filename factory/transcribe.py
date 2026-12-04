"""Local faster-whisper transcription with word timestamps."""

import ctypes
import importlib
import json
import os
import sys
import types
from pathlib import Path

from .lang import tr
from . import config

# Silero VAD threshold (default 0.5): lower keeps quiet speech, such as a cartoon under the streamer's voice.
VAD_THRESHOLD = 0.3

_NVIDIA_LIBS = ["cublas/lib/libcublasLt.so.12", "cublas/lib/libcublas.so.12", "cudnn/lib/libcudnn.so.9"]


def _prepend_to_path(dirs: list[str]) -> None:
    """Prepend `dirs` to this process's PATH, skipping entries already present (case/trailing-separator-insensitive)."""
    def norm(p: str) -> str:
        return p.replace("/", "\\").rstrip("\\").lower()

    entries = os.environ.get("PATH", "").split(os.pathsep)
    present = {norm(e) for e in entries if e}
    new = []
    for d in dirs:
        if norm(d) not in present:
            present.add(norm(d))
            new.append(d)
    if new:
        os.environ["PATH"] = os.pathsep.join(new + [e for e in entries if e])


def _preload_cuda_libs() -> None:
    """Load the CUDA wheels' shared libraries so ctranslate2 finds them without LD_LIBRARY_PATH."""
    try:
        import nvidia
    except ImportError:
        return
    root = Path(list(nvidia.__path__)[0])
    if config.IS_WINDOWS:
        # The Windows wheels ship DLLs in nvidia/<pkg>/bin. Two mechanisms are needed:
        # - os.add_dll_directory covers dependencies of extension modules (safe-search LoadLibrary);
        # - PATH covers ctranslate2, which loads cuBLAS/cuDNN lazily with the classic search order that uses PATH.
        dirs = [str(d) for d in sorted(root.glob("*/bin"))]
        for d in dirs:
            # The returned handle is dropped on purpose: the directory stays registered for the process lifetime.
            os.add_dll_directory(d)
        _prepend_to_path(dirs)
        return
    for rel in _NVIDIA_LIBS:
        p = root / rel
        if p.exists():
            ctypes.CDLL(str(p), mode=ctypes.RTLD_GLOBAL)
    for p in sorted((root / "cudnn/lib").glob("libcudnn_*.so.9")):
        ctypes.CDLL(str(p), mode=ctypes.RTLD_GLOBAL)


def _ensure_av() -> None:
    """Install a stub `av` module when PyAV cannot load (e.g. Windows Smart App Control blocks its DLLs).

    faster_whisper imports av at module level but only uses it to decode files; factory always passes numpy arrays.
    """
    try:
        importlib.import_module("av")
        return
    except ImportError:
        pass
    # A failed import can leave half-initialized submodules behind.
    for name in [n for n in sys.modules if n == "av" or n.startswith("av.")]:
        del sys.modules[name]
    stub = types.ModuleType("av")

    def _unavailable(name: str):
        if name.startswith("__"):  # keep import machinery and hasattr() probes working
            raise AttributeError(name)
        raise ImportError(
            f"PyAV is unavailable (its native extension failed to load); av.{name} cannot be used. "
            "Pass audio to faster-whisper as a numpy array instead of a file path."
        )

    stub.__getattr__ = _unavailable
    sys.modules["av"] = stub
    print(
        tr("[transcribe] PyAV indisponible (bloqué par Windows ?) ; décodage audio non utilisé, la transcription continue.",
           "[transcribe] PyAV unavailable (blocked by Windows?); audio decoding not used, transcription continues."),
        file=sys.stderr,
    )


def _whisper_model(*args, **kwargs):
    """Build a WhisperModel, importing CUDA libs and faster_whisper only when a model is really needed."""
    _preload_cuda_libs()
    _ensure_av()
    from faster_whisper import WhisperModel

    return WhisperModel(*args, **kwargs)


def _cuda_works() -> None:
    import numpy as np

    m = _whisper_model("tiny", device="cuda", compute_type="float16")
    list(m.transcribe(np.zeros(16000, dtype=np.float32), language="en")[0])


def pick_device() -> tuple[str, str]:
    try:
        _cuda_works()
        return "cuda", "float16"
    except Exception as e:  # any CUDA/cuDNN failure means CPU
        print(tr(f"[transcribe] GPU indisponible ({e}); transcription sur le processeur (plus lent).",
                 f"[transcribe] GPU unavailable ({e}); transcribing on the CPU (slower)."), file=sys.stderr)
        return "cpu", "int8"


def _decode(wav: Path, start: float, end: float | None, model: str, language: str):
    """The main pass's Whisper decoding of [start, end) of a 16 kHz WAV: (device, segment dicts in VOD seconds)."""
    # Decode ourselves: faster-whisper's PyAV path breaks with recent av releases.
    from scipy.io import wavfile

    rate, pcm = wavfile.read(wav)
    if rate != 16000:
        raise ValueError(f"{wav}: expected 16 kHz mono WAV, got {rate} Hz")
    pcm = pcm[int(start * rate):None if end is None else int(end * rate)]
    audio = pcm.astype("float32") / 32768.0
    device, compute = pick_device()
    segments, _ = _whisper_model(model, device=device, compute_type=compute).transcribe(
        audio, language=language, word_timestamps=True, vad_filter=True,
        vad_parameters={"threshold": VAD_THRESHOLD}, beam_size=5)

    def as_dict(s) -> dict:
        return {"start": round(start + s.start, 3), "end": round(start + s.end, 3), "text": s.text.strip(),
                "words": [{"start": round(start + w.start, 3), "end": round(start + w.end, 3), "word": w.word,
                           "prob": round(w.probability, 3)} for w in (s.words or [])]}

    return device, (as_dict(s) for s in segments)


def transcribe(wav: Path, out: Path, model: str = "large-v3", language: str = "en", start: float = 0.0,
               end: float | None = None) -> str:
    """Write the transcript of [start, end) (the whole file by default) to `out`, in file seconds, and return the
    device it ran on."""
    if start > 0 or end is not None:
        # Part of the VOD: hear the edges whole (as `coverage.cover` does for later pieces) and keep only the
        # words that start inside, so a word cut at an edge is neither lost nor doubled when the part grows.
        from .coverage import SEAM, words_inside

        device, decoded = _decode(wav, max(0.0, start - SEAM), None if end is None else end + SEAM, model, language)
        segments = (s for s in (words_inside(seg, start, end) for seg in decoded) if s)
    else:
        device, segments = _decode(wav, start, end, model, language)
    tmp = out.with_suffix(".partial")
    # Stream segments to disk as they are produced (a 3 h VOD takes a while).
    with tmp.open("w", encoding="utf-8") as f:
        f.write(f'{{"model": {json.dumps(model, ensure_ascii=False)}, "device": {json.dumps(device)}, "segments": [\n')
        for i, seg in enumerate(segments):
            f.write(("," if i else "") + json.dumps(seg, ensure_ascii=False) + "\n")
            f.flush()
        f.write("]}\n")
    tmp.replace(out)
    return device


def transcribe_window(wav: Path, start: float, end: float, language: str, model: str = "large-v3") -> list[dict]:
    """One more piece of the main pass, decoded the same way, as transcript segments in VOD seconds."""
    return list(_decode(wav, start, end, model, language)[1])


def merge_window(segments: list[dict], new: list[dict], start: float, end: float) -> list[dict]:
    """Replace the transcript segments that start inside [start, end) with `new` (already inside the window)."""
    kept = [s for s in segments if not start <= s["start"] < end]
    return sorted(kept + [s for s in new if start <= s["start"] < end], key=lambda s: s["start"])


def retranscribe_window(wav: Path, start: float, end: float, gain: float = 6.0, model: str = "large-v3",
                        language: str = "en") -> list[dict]:
    """Transcribe one window again, louder and without the VAD, as transcript segments in VOD seconds.

    The main pass misses the content's quiet speech (a cartoon under the streamer's voice sits ~10 dB below it)
    and then the clip's subtitles are bare; a boosted pass on just the passage a clip uses finds it."""
    import numpy as np
    from scipy.io import wavfile

    rate, pcm = wavfile.read(wav)
    if rate != 16000:
        raise ValueError(f"{wav}: expected 16 kHz mono WAV, got {rate} Hz")
    audio = np.clip(pcm[int(start * rate):int(end * rate)].astype("float32") / 32768.0 * gain, -1.0, 1.0)
    device, compute = pick_device()
    segments, _ = _whisper_model(model, device=device, compute_type=compute).transcribe(
        audio, language=language, word_timestamps=True, vad_filter=False, beam_size=5,
        condition_on_previous_text=False, no_speech_threshold=None, log_prob_threshold=None,
        compression_ratio_threshold=None)
    return [{"start": round(start + s.start, 3), "end": round(start + s.end, 3), "text": s.text.strip(),
             "words": [{"start": round(start + w.start, 3), "end": round(start + w.end, 3), "word": w.word,
                        "prob": round(w.probability, 3)} for w in (s.words or [])]}
            for s in segments if s.words]
