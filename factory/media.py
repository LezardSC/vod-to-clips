"""ffprobe info, audio extraction, loudness envelope, frame contact sheets."""

import json
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy.io import wavfile

from .lang import tr
from . import config


ERROR_TAIL = 800  # characters of stderr kept in the error message


class FfmpegError(Exception):
    """An ffmpeg/ffprobe call failed; `stderr` holds the tail of its error output."""

    def __init__(self, tool: str, stderr: str):
        self.tool = tool
        self.stderr = stderr
        super().__init__((tr(f"{tool} a échoué : {stderr}", f"{tool} failed: {stderr}") if stderr
                          else tr(f"{tool} a échoué", f"{tool} failed")))


def _run(tool: str, cmd: list[str], capture: bool, cwd: Path | None = None) -> bytes:
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE if capture else None, stderr=subprocess.PIPE, cwd=cwd)
    except FileNotFoundError as e:
        raise FfmpegError(tool, tr(f"{tool} est introuvable (installé et dans le PATH ?)", f"{tool} not found (installed and on the PATH?)")) from e
    if r.returncode != 0:
        raise FfmpegError(tool, r.stderr.decode(errors="replace").strip()[-ERROR_TAIL:])
    return r.stdout or b""


def ffmpeg(*args: str | Path, capture: bool = False, cwd: Path | None = None) -> bytes:
    """Run ffmpeg quietly, overwriting outputs; return stdout when `capture` (else b""). Raises FfmpegError."""
    return _run("ffmpeg", ["ffmpeg", "-v", "error", "-y", *map(str, args)], capture, cwd)


@dataclass
class VodInfo:
    duration: float
    width: int
    height: int
    fps: float
    audio_streams: int

    @classmethod
    def load(cls, path: Path) -> "VodInfo":
        return cls(**json.loads(Path(path).read_text()))


def probe(vod: Path) -> VodInfo:
    out = _run("ffprobe", ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(vod)], True)
    data = json.loads(out)
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    audio = [s for s in data["streams"] if s["codec_type"] == "audio"]
    return VodInfo(
        duration=float(data["format"]["duration"]),
        width=int(video["width"]),
        height=int(video["height"]),
        fps=float(Fraction(video["r_frame_rate"])),
        audio_streams=len(audio),
    )


def extract_audio(vod: Path, out: Path, stream: int = 0, rate: int = 16000) -> Path:
    ffmpeg("-i", vod, "-map", f"0:a:{stream}", "-vn", "-ac", "1", "-ar", str(rate), "-c:a", "pcm_s16le", out)
    return out


# Dynamic normalisation: the content's speech (a cartoon under the streamer's voice) sits ~10 dB below it, and
# Whisper's VAD drops it as silence unless quiet passages are brought up first.
SPEECH_FILTER = "dynaudnorm=f=250:g=31:m=30:p=0.9"


def normalize_speech(wav: Path, out: Path) -> Path:
    """Copy of `wav` with quiet passages raised, for transcription only (loudness and alignment keep the original)."""
    ffmpeg("-i", wav, "-af", SPEECH_FILTER, "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", out)
    return out


def loudness(wav: Path, hop: float = 0.5) -> np.ndarray:
    """RMS level in dBFS per hop, computed hop by hop on a memory-mapped WAV."""
    rate, data = wavfile.read(wav, mmap=True)
    n = int(rate * hop)
    count = len(data) // n
    db = np.empty(count, dtype=np.float32)
    for i in range(count):
        chunk = data[i * n:(i + 1) * n].astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(chunk * chunk)))
        db[i] = 20 * np.log10(max(rms, 1e-6))
    return db


def frame_sheets(vod: Path, start: float, end: float, every: float, out_dir: Path,
                 cols: int = 3, rows: int = 4, tile_w: int = 640) -> list[tuple[Path, float, float]]:
    """Contact sheets of the VOD between `start` and `end`, one frame every `every` seconds, each tile
    labelled with its VOD time. Returns (sheet path, first tile time, last tile time) for each sheet."""
    from PIL import Image, ImageDraw, ImageFont

    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink()
    ffmpeg("-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", vod,
           "-vf", f"fps=1/{every},scale={tile_w}:-2", "-q:v", "4", out_dir / "f_%04d.jpg")
    frames = sorted(out_dir.glob("f_*.jpg"))
    try:
        font = ImageFont.truetype(str(config.BUBBLE_FONT), 28)
    except OSError:
        font = ImageFont.load_default()
    per_sheet, sheets = cols * rows, []
    for n in range(0, len(frames), per_sheet):
        group = frames[n:n + per_sheet]
        with Image.open(group[0]) as first:
            cell_w, cell_h = first.size
        sheet = Image.new("RGB", (cols * cell_w, rows * cell_h))
        draw = ImageDraw.Draw(sheet)
        for k, f in enumerate(group):
            x, y = (k % cols) * cell_w, (k // cols) * cell_h
            with Image.open(f) as im:  # close it: Windows cannot unlink an open file
                sheet.paste(im, (x, y))
            t = start + (n + k) * every
            label = f"{int(t) // 3600}:{int(t) // 60 % 60:02d}:{int(t) % 60:02d}"
            draw.rectangle([x, y, x + 130, y + 36], fill=(0, 0, 0))
            draw.text((x + 6, y + 2), label, fill=(255, 255, 0), font=font)
        path = out_dir / f"sheet_{n // per_sheet + 1}.jpg"
        sheet.save(path, quality=85)
        sheets.append((path, start + n * every, start + (n + len(group) - 1) * every))
    for f in frames:
        f.unlink()
    return sheets
