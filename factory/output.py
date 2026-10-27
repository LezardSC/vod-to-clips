"""Published clips of a VOD: the record of what is in the output folder and the versions kept in previous/."""

import json
import os
import re
import shutil
import unicodedata
from pathlib import Path

from .lang import tr
from .paths import WorkDir
from .schemas import ClipFiles, Recipe, RenderedClips, SchemaError, load_json


class OutputError(Exception):
    pass


def slug(text: str, max_len: int = 40) -> str:
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:max_len].rstrip("-") or "clip"


def _read_rendered(wd: WorkDir) -> RenderedClips:
    if wd.rendered.exists():
        return load_json(RenderedClips, wd.rendered)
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
        mp4 = wd.output_dir / f"{i:02d}_{slug(recipe.post_title)}.mp4"
        if mp4.exists():
            # The file name matches the recipe's title, so this recipe (and its subtitle edits) is the rendered one:
            # it is the snapshot the first review round diffs against.
            rec.clips[i] = ClipFiles(mp4=str(mp4), txt=str(mp4.with_suffix(".txt")),
                                     safezone=str(mp4.with_name(f"{mp4.stem}_safezone.png")),
                                     recipe=recipe.model_dump(), subs=_read_subs(wd, i))
    save_rendered(wd, rec)
    return rec


def _read_subs(wd: WorkDir, moment_id: int) -> dict | None:
    path = wd.subs(moment_id)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None


def load_rendered(wd: WorkDir) -> RenderedClips:
    """The record of published clips; entries whose mp4 is gone are left out (not deleted from the file)."""
    rec = _read_rendered(wd)
    return RenderedClips(clips={i: c for i, c in rec.clips.items() if Path(c.mp4).exists()})


def save_rendered(wd: WorkDir, rec: RenderedClips) -> None:
    wd.rendered.write_text(rec.model_dump_json(indent=2), encoding="utf-8")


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


def retire(wd: WorkDir, moment_id: int) -> list[Path]:
    """Move the clip's current files to previous/ as <stem>.v<n>.*, forget it; returns the new paths."""
    rec = load_rendered(wd)
    clip = rec.clips.get(moment_id)
    if clip is None:
        return []
    mp4 = Path(clip.mp4)
    previous = wd.output_dir / "previous"
    previous.mkdir(parents=True, exist_ok=True)
    stem = mp4.stem
    v = next_version(previous, stem)
    moved = []
    for src, name in ((mp4, f"{stem}.v{v}.mp4"), (Path(clip.txt), f"{stem}.v{v}.txt"),
                      (Path(clip.safezone), f"{stem}.v{v}_safezone.png")):
        if src.exists():
            _move(src, previous / name)
            moved.append(previous / name)
    del rec.clips[moment_id]
    save_rendered(wd, rec)
    return moved


def _stage(src: Path, dst: Path) -> None:
    # A copy, not a move: the work dir and the clips folder can sit on different drives, which os.replace cannot cross.
    try:
        shutil.copy2(src, dst)
    except OSError as e:
        dst.unlink(missing_ok=True)
        raise OutputError(tr(f"impossible de copier {src.name} dans {dst.parent} : {e}",
                             f"cannot copy {src.name} to {dst.parent}: {e}")) from e


def publish(wd: WorkDir, moment_id: int, video: Path, safezone: Path, recipe: Recipe) -> Path:
    """Make `video` the current clip of the moment; the one it replaces goes to previous/."""
    out_dir = wd.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    mp4 = out_dir / f"{moment_id:02d}_{slug(recipe.post_title)}.mp4"
    png = out_dir / f"{mp4.stem}_safezone.png"
    txt = mp4.with_suffix(".txt")
    # Copied next to its final name first (hidden), so the swap below is a rename on one drive and the current clip
    # is gone only for that instant.
    part_mp4, part_png = out_dir / f".{mp4.stem}.partial.mp4", out_dir / f".{mp4.stem}.partial.png"
    try:
        _stage(video, part_mp4)
        _stage(safezone, part_png)
        retire(wd, moment_id)
        # Whatever still sits on the target names was not retired above (another VOD of the same date, or files the
        # record does not know): keep it as a version rather than overwrite it.
        if any(p.exists() for p in (mp4, txt, png)):
            previous = out_dir / "previous"
            previous.mkdir(exist_ok=True)
            v = next_version(previous, mp4.stem)
            for src, name in ((mp4, f"{mp4.stem}.v{v}.mp4"), (txt, f"{mp4.stem}.v{v}.txt"),
                               (png, f"{mp4.stem}.v{v}_safezone.png")):
                if src.exists():
                    _move(src, previous / name)
        _move(part_mp4, mp4)
        _move(part_png, png)
    finally:
        part_mp4.unlink(missing_ok=True)
        part_png.unlink(missing_ok=True)
    video.unlink(missing_ok=True)
    safezone.unlink(missing_ok=True)
    txt.write_text(f"{recipe.post_title}\n\n{recipe.post_description}\n", encoding="utf-8")
    rec = _read_rendered(wd)
    rec.clips[moment_id] = ClipFiles(mp4=str(mp4), txt=str(txt), safezone=str(png), recipe=recipe.model_dump(),
                                     subs=_read_subs(wd, moment_id))
    save_rendered(wd, rec)
    return mp4


def retitle(wd: WorkDir, moment_id: int) -> Path:
    """Title/description-only change: keep the current files as a version, rename them to the recipe's new title."""
    rec = load_rendered(wd)
    clip = rec.clips.get(moment_id)
    if clip is None:
        raise OutputError(tr(f"moment {moment_id} : aucun clip publié", f"moment {moment_id}: no published clip"))
    try:
        recipe = load_json(Recipe, wd.recipe(moment_id))
    except SchemaError as e:
        raise OutputError(str(e)) from e
    old_mp4, old_txt, old_png = Path(clip.mp4), Path(clip.txt), Path(clip.safezone)
    previous = wd.output_dir / "previous"
    previous.mkdir(parents=True, exist_ok=True)
    v = next_version(previous, old_mp4.stem)
    for src, name in ((old_mp4, f"{old_mp4.stem}.v{v}.mp4"), (old_txt, f"{old_mp4.stem}.v{v}.txt"),
                      (old_png, f"{old_mp4.stem}.v{v}_safezone.png")):
        if src.exists():
            shutil.copy2(src, previous / name)
    mp4 = wd.output_dir / f"{moment_id:02d}_{slug(recipe.post_title)}.mp4"
    png = wd.output_dir / f"{mp4.stem}_safezone.png"
    txt = mp4.with_suffix(".txt")
    if mp4 != old_mp4:
        for src, dst in ((old_mp4, mp4), (old_png, png)):
            if dst.exists():
                raise OutputError(tr(f"{dst.name} existe déjà", f"{dst.name} already exists"))
        _move(old_mp4, mp4)
        if old_png.exists():
            _move(old_png, png)
        if old_txt.exists() and old_txt != txt:
            old_txt.unlink()
    txt.write_text(f"{recipe.post_title}\n\n{recipe.post_description}\n", encoding="utf-8")
    # Only the title and description change in the snapshot: the video is the same render, so any other recipe
    # change still shows in `diff` and still needs a render.
    snapshot = None if clip.recipe is None else {**clip.recipe, "post_title": recipe.post_title,
                                                 "post_description": recipe.post_description}
    rec = _read_rendered(wd)
    rec.clips[moment_id] = clip.model_copy(update={"mp4": str(mp4), "txt": str(txt), "safezone": str(png),
                                                   "recipe": snapshot})
    save_rendered(wd, rec)
    return mp4
