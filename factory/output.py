"""Published clips of a VOD: the record of what is in the output folder and the versions kept in previous/."""

import json
import os
import re
import shutil
import unicodedata
from pathlib import Path

from . import history_entries
from .lang import tr
from .paths import WorkDir, write_atomic
from .schemas import ClipFiles, Recipe, RenderedClips, SchemaError, load_json


class OutputError(Exception):
    pass


def slug(text: str, max_len: int = 40) -> str:
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:max_len].rstrip("-") or "clip"


def read_rendered(wd: WorkDir) -> RenderedClips:
    if wd.rendered.exists():
        try:
            return load_json(RenderedClips, wd.rendered)
        except SchemaError:
            pass  # unreadable: rebuilt below like a missing one, so the VOD can still be reopened
    # A work dir rendered before the record existed: rebuild it from the recipes and the files in the output folder.
    rec = RenderedClips()
    for path in wd.recipes_dir.glob("*.json"):
        if not path.stem.isdigit():
            continue
        try:
            recipe = load_json(Recipe, path)
        except SchemaError:
            continue
        i = int(path.stem)
        mp4 = clip_path(wd, i, recipe)
        if mp4.exists():
            # The file name matches the recipe's title, so this recipe (and its subtitle edits) is the rendered one:
            # it is the snapshot the first review round diffs against.
            rec.clips[i] = ClipFiles(mp4=str(mp4), recipe=recipe.model_dump(), subs=read_subs(wd, i))
    save_rendered(wd, rec)
    return rec


def read_subs(wd: WorkDir, moment_id: int) -> dict | None:
    path = wd.subs(moment_id)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None


def load_rendered(wd: WorkDir) -> RenderedClips:
    """The record of published clips; entries whose mp4 is gone are left out (not deleted from the file)."""
    rec = read_rendered(wd)
    return RenderedClips(clips={i: c for i, c in rec.clips.items() if Path(c.mp4).exists()})


def save_rendered(wd: WorkDir, rec: RenderedClips) -> None:
    write_atomic(wd.rendered, rec.model_dump_json(indent=2))


def next_version(previous: Path, stem: str) -> int:
    """1 + the highest version of `stem` kept in `previous`, 1 if none."""
    pat = re.compile(rf"^{re.escape(stem)}\.v(\d+)[._]")
    found = [int(m.group(1)) for p in previous.iterdir() if (m := pat.match(p.name))] if previous.is_dir() else []
    return max(found, default=0) + 1


def _move(src: Path, dst: Path) -> None:
    try:
        os.replace(src, dst)
    except OSError as e:
        raise OutputError(tr(f"impossible de déplacer {src.name} : {e} (fermer le fichier, par ex. dans le lecteur de l'app, puis réessayer)",
                             f"cannot move {src.name}: {e} (close it, e.g. in the app's player, and retry)")) from e


def move_across(src: Path, dst: Path) -> None:
    """Move a file to a path that does not exist yet, across drives if needed (the work dir and the clips folder can
    sit on different drives, which os.replace cannot cross)."""
    if dst.exists():
        raise OutputError(tr(f"{dst.name} existe déjà", f"{dst.name} already exists"))
    try:
        shutil.move(src, dst)
    except OSError as e:
        if src.exists():  # copied but the original could not be removed (held open): undo the copy
            dst.unlink(missing_ok=True)
        raise OutputError(tr(f"impossible de déplacer {src.name} : {e} (fermer le fichier, par ex. dans le lecteur de l'app, puis réessayer)",
                             f"cannot move {src.name}: {e} (close it, e.g. in the app's player, and retry)")) from e


def _delete(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as e:
        raise OutputError(tr(f"impossible de supprimer {path.name} : {e} (fermer le fichier, par ex. dans le lecteur de l'app, puis réessayer)",
                             f"cannot delete {path.name}: {e} (close it, e.g. in the app's player, and retry)")) from e


def keep_version(out_dir: Path, stem: str, mp4: Path, keep=_move) -> list[Path]:
    """Keep a clip's mp4 in previous/ as <stem>.v<n>.mp4, moved by default; returns the new paths."""
    if not mp4.exists():
        return []
    previous = out_dir / "previous"
    previous.mkdir(parents=True, exist_ok=True)
    dst = previous / f"{stem}.v{next_version(previous, stem)}.mp4"
    keep(mp4, dst)
    return [dst]


def clip_path(wd: WorkDir, moment_id: int, recipe: Recipe) -> Path:
    """The mp4 a clip of this recipe is published as."""
    return wd.output_dir / f"{moment_id:02d}_{slug(recipe.post_title)}.mp4"


def retire(wd: WorkDir, moment_id: int) -> list[Path]:
    """Move the clip's current files to previous/ as <stem>.v<n>.*, forget it; returns the new paths."""
    rec = load_rendered(wd)
    clip = rec.clips.get(moment_id)
    if clip is None:
        return []
    mp4 = Path(clip.mp4)
    moved = keep_version(wd.output_dir, mp4.stem, mp4)
    del rec.clips[moment_id]
    save_rendered(wd, rec)
    return moved


def _set_aside(wd: WorkDir, moment_id: int) -> None:
    """Take the clip's current file out of the way before a new one is published: to previous/ outside a review;
    during one, into the clip's open undo entry, or deleted when that entry already holds the clip from before the
    change (the same change rendered twice)."""
    if history_entries.open_entry(wd, moment_id) is None:
        retire(wd, moment_id)
        return
    rec = load_rendered(wd)
    clip = rec.clips.get(moment_id)
    if clip is None:
        return
    slot = history_entries.replaced_slot(wd, moment_id)
    if slot is not None:
        move_across(Path(clip.mp4), slot)
    else:
        _delete(Path(clip.mp4))
    del rec.clips[moment_id]
    save_rendered(wd, rec)


def _stage(src: Path, dst: Path) -> None:
    # A copy, not a move: the work dir and the clips folder can sit on different drives, which os.replace cannot cross.
    try:
        shutil.copy2(src, dst)
    except OSError as e:
        dst.unlink(missing_ok=True)
        raise OutputError(tr(f"impossible de copier {src.name} dans {dst.parent} : {e}",
                             f"cannot copy {src.name} to {dst.parent}: {e}")) from e


def publish(wd: WorkDir, moment_id: int, video: Path, recipe: Recipe) -> Path:
    """Make `video` the current clip of the moment; the one it replaces goes to previous/ (during a review, to the
    clip's undo history)."""
    out_dir = wd.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    mp4 = clip_path(wd, moment_id, recipe)
    # Copied next to its final name first (hidden), so the swap below is a rename on one drive and the current clip
    # is gone only for that instant.
    part_mp4 = out_dir / f".{mp4.stem}.partial.mp4"
    try:
        _stage(video, part_mp4)
        _set_aside(wd, moment_id)
        # Whatever still sits on the target names was not retired above (another VOD of the same date, or files the
        # record does not know): keep it as a version rather than overwrite it.
        keep_version(out_dir, mp4.stem, mp4)
        _move(part_mp4, mp4)
    finally:
        part_mp4.unlink(missing_ok=True)
    video.unlink(missing_ok=True)
    rec = read_rendered(wd)
    rec.clips[moment_id] = ClipFiles(mp4=str(mp4), recipe=recipe.model_dump(), subs=read_subs(wd, moment_id))
    save_rendered(wd, rec)
    return mp4


def retitle(wd: WorkDir, moment_id: int) -> Path:
    """Title change: keep the current clip as a version (not during a review: undo renames it back), rename it to the
    recipe's new title."""
    rec = load_rendered(wd)
    clip = rec.clips.get(moment_id)
    if clip is None:
        raise OutputError(tr(f"moment {moment_id} : aucun clip publié", f"moment {moment_id}: no published clip"))
    try:
        recipe = load_json(Recipe, wd.recipe(moment_id))
    except SchemaError as e:
        raise OutputError(str(e)) from e
    old_mp4 = Path(clip.mp4)
    if history_entries.open_entry(wd, moment_id) is None:
        keep_version(wd.output_dir, old_mp4.stem, old_mp4, keep=shutil.copy2)
    mp4 = clip_path(wd, moment_id, recipe)
    if mp4 != old_mp4:
        if mp4.exists():
            raise OutputError(tr(f"{mp4.name} existe déjà", f"{mp4.name} already exists"))
        _move(old_mp4, mp4)
    # Only the title and description change in the snapshot: the video is the same render, so any other recipe
    # change still shows in `diff` and still needs a render.
    snapshot = None if clip.recipe is None else {**clip.recipe, "post_title": recipe.post_title,
                                                 "post_description": recipe.post_description}
    rec = read_rendered(wd)
    rec.clips[moment_id] = clip.model_copy(update={"mp4": str(mp4), "recipe": snapshot})
    save_rendered(wd, rec)
    return mp4
