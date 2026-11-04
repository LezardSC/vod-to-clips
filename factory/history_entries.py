"""Reading a clip's undo entries (see factory.history, which writes them): all that publishing a clip needs to know
of the history, so `output` does not depend on `history`."""

import json
from pathlib import Path

from .paths import WorkDir, write_atomic

VIDEO = "video.mp4"


def clip_dir(wd: WorkDir, moment_id: int) -> Path:
    return wd.history_dir / str(moment_id)


def entries(wd: WorkDir, moment_id: int) -> list[Path]:
    """The clip's entries, oldest first."""
    d = clip_dir(wd, moment_id)
    if not d.is_dir():
        return []
    return sorted((p for p in d.iterdir() if p.is_dir() and p.name.isdigit()), key=lambda p: int(p.name))


def newest(wd: WorkDir, moment_id: int) -> Path | None:
    found = entries(wd, moment_id)
    return found[-1] if found else None


def meta(entry: Path) -> dict:
    return json.loads((entry / "entry.json").read_text(encoding="utf-8"))


def set_meta(entry: Path, value: dict) -> None:
    write_atomic(entry / "entry.json", json.dumps(value, indent=2, ensure_ascii=False))


def open_entry(wd: WorkDir, moment_id: int) -> Path | None:
    """The clip's newest entry if its change is still being made."""
    entry = newest(wd, moment_id)
    return entry if entry is not None and meta(entry)["open"] else None


def replaced_slot(wd: WorkDir, moment_id: int) -> Path | None:
    """Where the clip replaced by a publish goes: the newest open entry's video.mp4 if it holds none yet."""
    entry = open_entry(wd, moment_id)
    if entry is None or (entry / VIDEO).exists():
        return None
    return entry / VIDEO
