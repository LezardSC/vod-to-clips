"""Undo history of a review session: one entry per change to a clip, holding the clip's files from before the change
and, once it is replaced, the clip's video from before the change.

Layout: <WD>/history/<id>/<n>/ (n = 1, 2, … oldest first) with entry.json {"mp4", "kind", "open"}, recipe.json,
subs.json (absent if the clip had none), layout.json, layout_src.json (which window the layout counts for), moment.json (its entry of moments.json), rendered.json (the
clip's record in <WD>/rendered.json, absent if it had none) and video.mp4.
An entry is open while its change is being made: a publish then moves the replaced clip into it.
"""

import json
import os
import shutil
from pathlib import Path
from typing import Literal

from . import output, render
from .history_entries import VIDEO, clip_dir, entries, meta, newest, set_meta
from .lang import tr
from .paths import WorkDir
from .schemas import ClipFiles, Recipe

_FILES = ("recipe.json", "subs.json", "layout.json", "layout_src.json")
_MOMENT = "moment.json"
_RECORD = "rendered.json"
_UNDONE = "undone.mp4"  # the clip an undo is replacing, for the instant between its two moves

State = dict[str, str | None]  # file name in an entry -> its text, None when the clip has no such file


class HistoryError(Exception):
    pass


# --- reading ----------------------------------------------------------------------------------------------------

def _clip_ids(wd: WorkDir) -> list[int]:
    if not wd.history_dir.is_dir():
        return []
    return sorted(int(p.name) for p in wd.history_dir.iterdir() if p.is_dir() and p.name.isdigit())


def _sources(wd: WorkDir, moment_id: int) -> dict[str, Path]:
    return {"recipe.json": wd.recipe(moment_id), "subs.json": wd.subs(moment_id), "layout.json": wd.layout(moment_id),
            "layout_src.json": wd.layout_src(moment_id)}


def _moments(wd: WorkDir) -> dict:
    return json.loads(wd.moments.read_text(encoding="utf-8"))


def _state(wd: WorkDir, moment_id: int) -> State:
    """The clip's current files."""
    st: State = {name: p.read_text(encoding="utf-8") if p.exists() else None
                 for name, p in _sources(wd, moment_id).items()}
    moment = next((m for m in _moments(wd)["moments"] if m.get("id") == moment_id), None) if wd.moments.exists() else None
    st[_MOMENT] = None if moment is None else json.dumps(moment, indent=2, ensure_ascii=False)
    return st


def _saved(entry: Path) -> State:
    """The clip's files saved in an entry."""
    return {name: (entry / name).read_text(encoding="utf-8") if (entry / name).exists() else None
            for name in (*_FILES, _MOMENT)}


def _parsed(text: str | None):
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def _same(a: State, b: State, ignore_post: bool = False) -> bool:
    """Same files (compared as JSON); with `ignore_post`, the recipes may differ in their post title and description."""
    for name in a:
        x, y = _parsed(a[name]), _parsed(b[name])
        if ignore_post and name == "recipe.json" and isinstance(x, dict) and isinstance(y, dict):
            x, y = ({k: v for k, v in r.items() if k not in ("post_title", "post_description")} for r in (x, y))
        if x != y:
            return False
    return True


# --- writing the clip's files back ------------------------------------------------------------------------------

def _writes(wd: WorkDir, moment_id: int, state: State) -> dict[Path, str | None]:
    """What putting `state` back writes: each file's text, None to delete it. A state without a moment leaves
    moments.json alone."""
    writes: dict[Path, str | None] = {p: state[name] for name, p in _sources(wd, moment_id).items()}
    if state[_MOMENT] is not None:
        moment = json.loads(state[_MOMENT])
        ml = _moments(wd)
        ids = [m.get("id") for m in ml["moments"]]
        if moment_id in ids:
            ml["moments"][ids.index(moment_id)] = moment
        else:
            ml["moments"].append(moment)
        writes[wd.moments] = json.dumps(ml, indent=2, ensure_ascii=False)
    return writes


def _stage(writes: dict[Path, str | None]) -> list[tuple[Path, Path | None]]:
    """Write every new text next to its file first, so a file that cannot be written fails before any is changed."""
    staged: list[tuple[Path, Path | None]] = []
    try:
        for path, text in writes.items():
            tmp = None
            if text is not None:
                tmp = path.with_name(f".{path.name}.tmp")
                tmp.write_text(text, encoding="utf-8")
            staged.append((path, tmp))
    except OSError as e:
        _discard(staged)
        raise output.OutputError(tr(f"impossible d'écrire {path} : {e}", f"cannot write {path}: {e}")) from e
    return staged


def _discard(staged: list[tuple[Path, Path | None]]) -> None:
    for _, tmp in staged:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def _commit(staged: list[tuple[Path, Path | None]]) -> None:
    for path, tmp in staged:
        if tmp is None:
            path.unlink(missing_ok=True)
        else:
            os.replace(tmp, path)


def _put_back(wd: WorkDir, moment_id: int, state: State) -> None:
    _commit(_stage(_writes(wd, moment_id, state)))


def _drop(wd: WorkDir, moment_id: int, entry: Path) -> None:
    shutil.rmtree(entry)
    d = clip_dir(wd, moment_id)
    if d.is_dir() and not any(d.iterdir()):
        d.rmdir()


def _record(entry: Path) -> ClipFiles | None:
    """The clip's rendered.json record when the entry was made."""
    path = entry / _RECORD
    return ClipFiles.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else None


def _put_clip_back(wd: WorkDir, moment_id: int, video: Path, record: ClipFiles | None) -> None:
    """A publish into this entry failed partway, or must be taken back: `video` (the clip set aside) becomes the
    current clip again, under `record`. A path taken since goes to previous/ instead, so nothing is lost."""
    if record is None or not video.exists():
        return
    mp4 = Path(record.mp4)
    if mp4.exists():
        output.keep_version(wd.output_dir, mp4.stem, video, keep=output.move_across)
        return
    output.move_across(video, mp4)
    rec = output.read_rendered(wd)
    rec.clips[moment_id] = record
    output.save_rendered(wd, rec)


# --- the history ------------------------------------------------------------------------------------------------

def snapshot(wd: WorkDir, moment_id: int, kind: Literal["manual", "agent"]) -> int:
    """Save the clip's files before a change, in a new open entry; returns its number."""
    state = _state(wd, moment_id)
    if state["recipe.json"] is None:
        raise HistoryError(tr(f"clip {moment_id} : pas de recette, rien à sauvegarder",
                              f"clip {moment_id}: no recipe, nothing to save"))
    last = newest(wd, moment_id)
    n = int(last.name) + 1 if last else 1
    entry = clip_dir(wd, moment_id) / str(n)
    clip = output.load_rendered(wd).clips.get(moment_id)
    entry.mkdir(parents=True)
    try:
        for name, text in state.items():
            if text is not None:
                (entry / name).write_text(text, encoding="utf-8")
        if clip is not None:
            (entry / _RECORD).write_text(clip.model_dump_json(indent=2), encoding="utf-8")
        set_meta(entry, {"mp4": clip.mp4 if clip else None, "kind": kind, "open": True})
    except BaseException:
        _drop(wd, moment_id, entry)
        raise
    return n


def close(wd: WorkDir, moment_id: int) -> None:
    """The change is over: a later publish no longer goes to this entry."""
    entry = newest(wd, moment_id)
    if entry is not None:
        set_meta(entry, {**meta(entry), "open": False})


def steps(wd: WorkDir, moment_id: int) -> int:
    """How many changes of the clip can be undone."""
    return len(entries(wd, moment_id))


def prune(wd: WorkDir) -> list[int]:
    """After an agent round: close every open entry, drop those of clips the round did not change; returns the ids
    of the clips whose open entry was kept."""
    kept = []
    for i in _clip_ids(wd):
        for entry in entries(wd, i):
            info = meta(entry)
            if not info["open"]:
                continue
            set_meta(entry, {**info, "open": False})
            if not (entry / VIDEO).exists() and _same(_saved(entry), _state(wd, i)):
                _drop(wd, i, entry)
            elif i not in kept:
                kept.append(i)
    return kept


def rollback(wd: WorkDir, moment_id: int) -> None:
    """A manual edit failed: put the clip's files back, and its clip if the failed publish had set it aside in the
    entry, then forget the entry."""
    entry = newest(wd, moment_id)
    if entry is None:
        return
    _put_clip_back(wd, moment_id, entry / VIDEO, _record(entry))
    _put_back(wd, moment_id, _saved(entry))
    _drop(wd, moment_id, entry)


def undo(wd: WorkDir, moment_id: int) -> Path:
    """Undo the clip's last change: its files, and its video when the entry holds it (no render); the undone clip
    is discarded. Returns the current .mp4. Files are left as they were when it fails."""
    entry = newest(wd, moment_id)
    if entry is None:
        raise HistoryError(tr(f"clip {moment_id} : rien à annuler", f"clip {moment_id}: nothing to undo"))
    info, saved = meta(entry), _saved(entry)
    recipe = Recipe.model_validate_json(saved["recipe.json"])
    target = output.clip_path(wd, moment_id, recipe)
    clip = output.load_rendered(wd).clips.get(moment_id)
    current = Path(clip.mp4) if clip else None
    video = entry / VIDEO
    before = _state(wd, moment_id)

    staged = _stage(_writes(wd, moment_id, saved))
    rerender = False
    try:
        if target.exists() and target != current:
            raise output.OutputError(tr(f"{target.name} existe déjà", f"{target.name} already exists"))
        if video.exists():
            undone = entry / _UNDONE
            if current is not None:
                output.move_across(current, undone)
            try:
                output.move_across(video, target)
            except output.OutputError:
                if current is not None:
                    output.move_across(undone, current)
                raise
        elif current is not None and _same(before, saved, ignore_post=True):
            if target != current:
                output.move_across(current, target)
        else:
            rerender = True
    except BaseException:
        _discard(staged)
        raise
    _commit(staged)

    if rerender:
        # Open again so the publish moves the undone clip into this entry, deleted with it below.
        set_meta(entry, {**info, "open": True})
        try:
            target = render.render_clip(wd, moment_id)
        except BaseException:
            _put_clip_back(wd, moment_id, video, clip)
            _put_back(wd, moment_id, before)
            set_meta(entry, info)
            raise

    if not rerender:  # a render recorded its own clip
        # The record from before the change: it may lag behind the files when they had changes not rendered yet.
        record = _record(entry) or ClipFiles(mp4=str(target), recipe=recipe.model_dump(),
                                             subs=output.read_subs(wd, moment_id))
        rec = output.read_rendered(wd)
        rec.clips[moment_id] = record.model_copy(update={"mp4": str(target)})
        output.save_rendered(wd, rec)
    _drop(wd, moment_id, entry)
    return target


def _recover_undone(wd: WorkDir, moment_id: int) -> None:
    """An undo whose moves failed both ways left the current clip in its entry: put it back at its path (OutputError,
    history kept, when that cannot be done)."""
    for entry in entries(wd, moment_id):
        undone = entry / _UNDONE
        if not undone.exists():
            continue
        clip = output.read_rendered(wd).clips.get(moment_id)
        if clip is None or Path(clip.mp4).exists():
            raise output.OutputError(tr(f"clip {moment_id} : {undone} n'a pas pu être remis à sa place, le récupérer à la main",
                                        f"clip {moment_id}: {undone} could not be put back, recover it by hand"))
        output.move_across(undone, Path(clip.mp4))


def finish(wd: WorkDir) -> list[Path]:
    """End of the review session: for each clip, the version from before its first change goes to previous/, every
    other replaced version is deleted with the history. Returns the paths moved to previous/."""
    moved: list[Path] = []
    for i in _clip_ids(wd):
        _recover_undone(wd, i)
        # The first entry holding a video: earlier entries changed only the title, so this is the clip from before
        # the session (under the name it had when it was replaced).
        for entry in entries(wd, i):
            if (entry / VIDEO).exists():
                mp4 = meta(entry)["mp4"]
                stem = Path(mp4).stem if mp4 else f"{i:02d}_clip"
                moved += output.keep_version(wd.output_dir, stem, entry / VIDEO, keep=output.move_across)
                break
        # Dropped clip by clip: finishing again after a failure does not move an in-between version.
        shutil.rmtree(clip_dir(wd, i))
    if wd.history_dir.exists():
        shutil.rmtree(wd.history_dir)
    return moved
