"""Test environment: a frozen snapshot of one run (dev/demo/) that the app's demo mode and demo-render use."""

import json
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

from . import config, page
from .chat import ChatMessage, load_messages
from .lang import tr
from .paths import DemoWorkDir, WorkDir
from .prefs import EditingPrefs, Preferences, load_prefs
from .render import ensure_extract, extract_covers, render_clip
from .schemas import Box, ChatPopup, Layout, Moment, MomentList, Recipe, Span, Zoom, load_json

DEMO_DIR = config.PROJECT / "dev" / "demo"

# What render_clip and the validation screen read; the heavy audio and the timeline stay behind.
COPIED = ("moments.json", "chat.json", "chat_raw.json", "transcript.json", "state.json", "info.json", "offset.json",
          "layouts", "recipes", "subs", "extracts")

SHOWCASE_SECONDS = 30.0
SHOWCASE_POPUPS = 2
# Content zoom focus when the layout has no content box: the middle of a 1920x1080 frame.
DEFAULT_FOCUS = Box(x=480, y=270, w=960, h=540)


class DemoError(Exception):
    pass


def showcase_recipe(moment: Moment, messages: list[ChatMessage], layout: Layout | None) -> Recipe | None:
    """A recipe using what a typical recipe lacks (chat pop-ups, a content zoom); None without chat in the span."""
    span = Span(start=moment.start, end=min(moment.end, moment.start + SHOWCASE_SECONDS))
    inside = [m for m in messages if span.start <= m.t <= span.end][:SHOWCASE_POPUPS]
    if not inside:
        return None
    length = span.end - span.start
    focus = layout.content if layout and layout.content else DEFAULT_FOCUS
    return Recipe(moment_id=moment.id, spans=[span],
                  zooms=[Zoom(start=span.start + 0.4 * length, end=span.start + 0.5 * length,
                              target="content", focus=focus)],
                  # A pop-up shown late would be cut by the clip's end: pull it back so it is fully seen.
                  hook=moment.hook, popups=[ChatPopup(comment_id=m.id, at=max(span.start, min(m.t, span.end - 4.0)))
                                            for m in inside],
                  post_title=moment.hook, post_description="Demo recipe (pop-ups + content zoom).")


def _relative(p: Path | None, root: Path) -> str | None:
    return p.relative_to(root).as_posix() if p else None


def write_demo_json(dest: Path, offset: float | None, items: list[dict], clips: list[str]) -> Path:
    """dest/demo.json: the validation payload with file paths relative to dest (POSIX), plus the rendered clips."""
    moments = [{**it, **{k: _relative(it[k], dest) for k in page.FILE_FIELDS}} for it in items]
    out = dest / "demo.json"
    out.write_text(json.dumps({"offset": offset, "moments": moments, "clips": clips}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    return out


def _inside(p: Path, root: Path) -> bool:
    return p.resolve().is_relative_to(root.resolve())


def _remove(dest: Path) -> None:
    """Delete a previous snapshot whole, or not at all (on Windows the demo app may hold one of its files open)."""
    trash = Path(tempfile.mkdtemp(prefix=".demo-old-", dir=dest.parent))
    try:
        # A rename fails while any file inside is open, before anything is deleted.
        dest.rename(trash / dest.name)
    except OSError as e:
        trash.rmdir()
        raise DemoError(tr(f"impossible de remplacer {dest} ({e.strerror}) : fermer l'app de démo (npm run demo) "
                           f"puis relancer demo-snapshot",
                           f"cannot replace {dest} ({e.strerror}): close the demo app (npm run demo), "
                           f"then run demo-snapshot again")) from e
    shutil.rmtree(trash, ignore_errors=True)


def snapshot(src: WorkDir, dest: Path = DEMO_DIR,
             progress: Callable[[int, int], None] | None = None) -> tuple[Path, str | None]:
    """Copy src's cache into dest (emptied first), add a showcase recipe, build the validation assets.

    Returns (dest, warning); warning is a sentence when no showcase recipe could be made."""
    dest = Path(dest)
    if (_inside(dest, config.WORK_ROOT) or _inside(src.dir, dest) or _inside(dest, config.CLIPS_ROOT)
            or _inside(src.vod, dest)):
        raise DemoError(tr(f"destination refusée : {dest} contient ou touche des données réelles (cache, clips ou VOD)",
                           f"destination refused: {dest} holds or touches real data (cache, clips or VOD)"))
    # Only a previous snapshot (or an empty folder) is ever emptied.
    if dest.exists() and any(dest.iterdir()) and not (dest / "demo.json").exists():
        raise DemoError(tr(f"destination refusée : {dest} n'est pas vide et n'est pas un snapshot de démo",
                           f"destination refused: {dest} is not empty and is not a demo snapshot"))
    if not src.moments.exists():
        raise DemoError(tr(f"pas de moments.json dans {src.dir} : cette VOD n'a pas encore de run à figer",
                           f"no moments.json in {src.dir}: this VOD has no run to freeze yet"))
    if dest.exists():
        _remove(dest)
    dest.mkdir(parents=True)
    for name in COPIED:
        p = src.dir / name
        if p.is_dir():
            shutil.copytree(p, dest / name)
        elif p.exists():
            shutil.copy2(p, dest / name)

    wd = DemoWorkDir(dest, vod=src.vod)
    messages = load_messages(wd.chat)
    warning = tr("aucun moment sans recette n'a à la fois un layout et un message de chat : pas de recette vitrine",
                 "no moment without a recipe has both a layout and a chat message: no showcase recipe")
    for m in load_json(MomentList, wd.moments).moments:
        # render_clip needs the layout: a showcase without one could not be rendered.
        if wd.recipe(m.id).exists() or not wd.layout(m.id).exists():
            continue
        recipe = showcase_recipe(m, messages, load_json(Layout, wd.layout(m.id)))
        if recipe:
            wd.recipe(m.id).write_text(recipe.model_dump_json(indent=2), encoding="utf-8")
            ensure_extract(wd, m.id, recipe.spans)
            warning = None
            break

    offset, items = page.collect(wd, progress)
    write_demo_json(dest, offset, items, clips=[])
    return dest, warning


def render_demo(root: Path = DEMO_DIR, ids: list[int] | None = None, prefs_file: Path | None = None) -> list[Path]:
    """Render the snapshot's clips into root/out (every moment with a recipe by default); no VOD, no Claude.

    `prefs_file` (a preferences JSON, as the app saves it) sets the look for this run only: subtitles, layout and
    zoom strength. Its editing rules are left out (the demo recipes always have a hook, pop-ups and zooms) and
    nothing is written, so the next run without it renders the snapshot's own look again."""
    root = Path(root)
    demo_json = root / "demo.json"
    if not demo_json.exists():
        raise DemoError(tr(f"pas de snapshot de démo dans {root} : lancer « uv run python -m factory demo-snapshot <vod> »",
                           f"no demo snapshot in {root}: run \"uv run python -m factory demo-snapshot <vod>\""))
    wd = DemoWorkDir(root)
    if prefs_file is not None:
        given = load_prefs(prefs_file)
        look = Preferences(subtitles=given.subtitles, layout=given.layout,
                           editing=EditingPrefs(zoom_strength=given.editing.zoom_strength))
        wd.prefs = lambda: look
    known = [m.id for m in load_json(MomentList, wd.moments).moments]
    with_recipe = [i for i in known if wd.recipe(i).exists()]
    if ids is None:
        ids = with_recipe
    bad = [i for i in ids if i not in with_recipe]
    if bad:
        listed = ", ".join(map(str, with_recipe))
        reason = (tr("absent de moments.json", "not in moments.json") if bad[0] not in known
                  else tr("sans recette", "has no recipe"))
        raise DemoError(tr(f"clip {bad[0]} : {reason} (moments avec une recette : {listed or 'aucun'})",
                           f"clip {bad[0]}: {reason} (moments with a recipe: {listed or 'none'})"))
    out = []
    for i in ids:
        recipe = load_json(Recipe, wd.recipe(i))
        if not extract_covers(wd, i, recipe.spans):
            raise DemoError(tr(f"clip {i} : la recette sort de l'extrait du snapshot (pas de VOD en mode démo) ; "
                               f"refaire demo-snapshot ou raccourcir les spans",
                               f"clip {i}: the recipe goes past the snapshot's extract (no VOD in demo mode); "
                               f"redo demo-snapshot or shorten the spans"))
        out.append(render_clip(wd, i))
    data = json.loads(demo_json.read_text(encoding="utf-8"))
    data["clips"] = [p.relative_to(root).as_posix() for p in out]
    demo_json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return out
