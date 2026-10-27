"""Rules a recipe must satisfy, shared by `check recipe`, `render` and the renderer."""

from . import media
from .paths import WorkDir
from .chat import load_messages
from .schemas import Layout, Recipe, SchemaError, load_json

ZOOM_WITHOUT_CAMERA = ("recipe {id}: zoom impossible, the layout is \"content only\" (no camera); "
                       "remove the zooms or fix the layout")


def vod_duration(wd: WorkDir) -> float:
    if wd.info.exists():
        return media.VodInfo.load(wd.info).duration
    return media.probe(wd.vod).duration


def outside_vod_problems(wd: WorkDir, what: str, windows: list[tuple[float, float]]) -> list[str]:
    dur = vod_duration(wd)
    return [f"{what}: {a:.1f}-{b:.1f} s is outside the VOD (duration {dur:.1f} s). Times are local-file "
            f"seconds; a live time must be converted with the chat offset."
            for a, b in windows if a < 0 or b > dur + 0.05]


def recipe_problems(wd: WorkDir, recipe: Recipe) -> list[str]:
    """Everything wrong with a recipe against the VOD, the layout and the chat (empty list = fine)."""
    problems = outside_vod_problems(wd, f"recipe {recipe.moment_id}", [(sp.start, sp.end) for sp in recipe.spans])
    if any(z.target == "face" for z in recipe.zooms):
        try:
            lay = load_json(Layout, wd.layout(recipe.moment_id))
        except SchemaError:  # no layout yet: the renderer reports it
            lay = None
        if lay is not None and lay.scene == "content_only":
            problems.append(ZOOM_WITHOUT_CAMERA.format(id=recipe.moment_id))
    if recipe.popups:
        known = {m.id for m in load_messages(wd.chat)}
        problems += [f"recipe {recipe.moment_id}: popup, unknown chat message {p.comment_id} "
                     f"(valid ids: field \"id\" of chat.json)" for p in recipe.popups if p.comment_id not in known]
    return problems
