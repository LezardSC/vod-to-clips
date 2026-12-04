"""Path conversion and the per-VOD work directory."""

import datetime as dt
import json
import os
import re
import subprocess
from pathlib import Path

from . import config
from .lang import tr
from .schemas import SchemaError

_WIN_DRIVE = re.compile(r"^([A-Za-z]):[\\/](.*)$")


def local_path(p: str) -> Path:
    """A user-typed path as a Path; Windows drive letters become /mnt/<d>/ under WSL."""
    s = p.strip().strip("'\"")
    m = _WIN_DRIVE.match(s)
    if m and config.IS_WSL:
        return Path("/mnt") / m.group(1).lower() / m.group(2).replace("\\", "/")
    return Path(s)


def native_path(p: Path) -> str:
    """The path as the tools expect it: Windows programs under WSL (wslpath -w), identity elsewhere."""
    if not config.IS_WSL:
        return str(p)
    return subprocess.run(["wslpath", "-w", str(p)], capture_output=True, text=True, check=True).stdout.strip()


def open_path(p: Path) -> None:
    """Open a file or folder with the desktop's default handler."""
    if config.IS_WINDOWS:
        os.startfile(p)  # type: ignore[attr-defined]
    elif config.IS_WSL:
        # explorer.exe returns a non-zero exit code even on success.
        subprocess.run(["explorer.exe", native_path(p)], check=False)
    else:
        # Popen: some handlers only return once the viewer is closed.
        subprocess.Popen(["xdg-open", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def write_atomic(path: Path, text: str) -> None:
    """Write `text` (UTF-8) through a temporary file: a crash or a kill never leaves `path` half written."""
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def vod_date(vod: Path) -> str:
    m = re.match(r"(\d{4}-\d{2}-\d{2})", vod.name)
    if m:
        return m.group(1)
    return dt.date.fromtimestamp(vod.stat().st_mtime).isoformat()


def _vod_size(vod: Path) -> int | None:
    try:
        return vod.stat().st_size
    except OSError:
        return None


def _clean(stem: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", stem)


def _dir_name(stem: str, root: Path | None = None) -> str:
    """The VOD stem as a directory name every filesystem accepts (Windows forbids <>:"/\\|?* and trailing dots/spaces,
    and long names blow the 260-character path limit once the work files are added).

    A cache made before names were cut to 60 characters keeps its full name."""
    name = _clean(stem)[:60].rstrip(". ") or "vod"
    full = _clean(stem).rstrip(". ")
    if root is not None and full != name and not (root / name).exists() and (root / full).is_dir():
        return full
    return name


def _dir_for(root: Path, vod: Path) -> Path:
    """work/<stem>/, or work/<stem>-<hash> when another VOD with the same name already owns it (nothing is created).

    A VOD is identified by its file size, so moving it keeps its cache. A directory without a
    fingerprint (made before this existed) is adopted by the first VOD that asks for it.
    """
    size = _vod_size(vod)
    name = _dir_name(vod.stem, root)
    base = root / name
    fingerprint = base / "source.json"
    if size is not None and base.exists() and fingerprint.exists():
        if json.loads(fingerprint.read_text()).get("size") != size:
            base = root / f"{name}-{size:x}"
    return base


def _claim_dir(root: Path, vod: Path) -> Path:
    """The VOD's work dir, created with its fingerprint if needed."""
    size = _vod_size(vod)
    base = _dir_for(root, vod)
    fingerprint = base / "source.json"
    base.mkdir(parents=True, exist_ok=True)
    if size is not None and not fingerprint.exists():
        fingerprint.write_text(json.dumps({"size": size}))
    return base


class WorkDir:
    """Cache directory for one VOD: work/<vod-stem>/ (suffixed if the name is already taken)."""

    def __init__(self, vod: Path, root: Path | None = None):
        self.vod = Path(vod)
        self._bind(_claim_dir(Path(root or config.WORK_ROOT), self.vod))

    @classmethod
    def existing(cls, vod: Path, root: Path | None = None) -> "WorkDir | None":
        """The VOD's work dir if `prepare` already made it; None (and nothing created) otherwise."""
        if not _dir_for(Path(root or config.WORK_ROOT), Path(vod)).is_dir():
            return None
        return cls(vod, root)

    def _bind(self, d: Path) -> None:
        self.dir = d
        self.info = d / "info.json"
        self.audio_mix = d / "audio_mix.wav"
        self.audio_voice = d / "audio_voice.wav"
        self.audio_speech = d / "audio_speech.wav"
        self.loudness = d / "loudness.json"
        self.voice_loudness = d / "voice_loudness.json"
        self.transcript = d / "transcript.json"
        self.chat_raw = d / "chat_raw.json"
        self.twitch_audio = d / "twitch_audio.m4a"
        self.chat = d / "chat.json"
        self.offset = d / "offset.json"
        self.hints = d / "hints.json"
        self.moments = d / "moments.json"
        self.state = d / "state.json"
        self.instructions = d / "instructions.txt"  # the streamer's instructions for the agents (prepare)
        self.rendered = d / "rendered.json"
        self.preferences = d / "preferences.json"  # snapshot taken when editing starts (factory.prefs.snapshot)
        # Subdirectories are created once, here, not as a side effect of reading an attribute.
        self.timeline_dir, self.layouts_dir, self.extracts_dir, self.recipes_dir, self.subs_dir = (
            self._subdir(n) for n in ("timeline", "layouts", "extracts", "recipes", "subs"))

    def _subdir(self, name: str) -> Path:
        d = self.dir / name
        d.mkdir(exist_ok=True)
        return d

    # Per-moment files.
    def recipe(self, i: int) -> Path:
        return self.recipes_dir / f"{i}.json"

    def layout(self, i: int) -> Path:
        return self.layouts_dir / f"{i}.json"

    def layout_src(self, i: int) -> Path:
        return self.layouts_dir / f"{i}.src.json"

    def layout_debug(self, i: int) -> Path:
        return self.layouts_dir / f"{i}_debug.png"

    def subs(self, i: int) -> Path:
        return self.subs_dir / f"{i}.json"

    def extract(self, i: int) -> Path:
        return self.extracts_dir / f"{i}.mp4"

    @property
    def output_dir(self) -> Path:
        return config.CLIPS_ROOT / vod_date(self.vod)

    @property
    def history_dir(self) -> Path:
        """Undo entries of a review session (factory.history); it exists only while a session is open."""
        return self.dir / "history"

    def _load_state(self) -> dict:
        if not self.state.exists():
            return {}
        try:
            return json.loads(self.state.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise SchemaError(tr(f"{self.state} illisible ({e}) : le supprimer refait toutes les étapes de `prepare`",
                                 f"{self.state} is unreadable ({e}): deleting it redoes every `prepare` step")) from e

    def _save_state(self, st: dict) -> None:
        write_atomic(self.state, json.dumps(st, indent=2, ensure_ascii=False))

    def is_done(self, step: str) -> bool:
        return self._load_state().get(step, {}).get("done", False)

    def meta(self, step: str) -> dict:
        return self._load_state().get(step, {})

    def language(self) -> str:
        """Language the VOD was transcribed in (its clips are written in it); work dirs from before it was
        recorded are all French."""
        language = self.meta("transcribe").get("language", "fr")
        if language not in config.CENSOR_PATTERNS:
            supported = ", ".join(sorted(config.CENSOR_PATTERNS))
            raise SchemaError(tr(f"langue de clip non prise en charge '{language}' dans {self.state} (possibles : {supported})",
                                 f"unsupported clip language '{language}' in {self.state} (supported: {supported})"))
        return language

    def prefs(self):
        """The preferences this VOD's clips are edited with; defaults for a VOD edited before they existed."""
        from .prefs import load_prefs
        return load_prefs(self.preferences)

    def mark_done(self, step: str, **meta) -> None:
        st = self._load_state()
        st[step] = {"done": True, **meta}
        self._save_state(st)

    def selection(self) -> tuple[float, float] | None:
        """The part of the VOD the streamer asked to process, or None for the whole VOD."""
        sel = self._load_state().get("selection")
        return None if sel is None else (sel["from"], sel["to"])

    def set_selection(self, start: float, end: float) -> None:
        st = self._load_state()
        st["selection"] = {"from": start, "to": end}
        self._save_state(st)

    def reset(self, step: str) -> None:
        st = self._load_state()
        st.pop(step, None)
        self._save_state(st)


class DemoWorkDir(WorkDir):
    """A work dir held in a fixed folder (the demo snapshot): no fingerprint, output under <root>/out.

    `vod` is the real VOD while the snapshot is made; afterwards it is a path that does not exist."""

    def __init__(self, root: Path, vod: Path | None = None):
        self.vod = Path(vod) if vod else Path(root) / "source.mp4"
        Path(root).mkdir(parents=True, exist_ok=True)
        self._bind(Path(root))

    @property
    def output_dir(self) -> Path:
        return self.dir / "out"
