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


PREF_OFF = ('recipe {id}: {what} are off in the streamer\'s preferences; {fix} (add "{rule}" to "waived" only '
            'when the streamer explicitly asked for it on this clip)')


def preference_problems(wd: WorkDir, recipe: Recipe) -> list[str]:
    """What the recipe does that the VOD's preferences turn off, unless the clip waives that rule."""
    p = wd.prefs().editing
    broken = [("zooms", not p.zooms and any(z.target == "face" for z in recipe.zooms), "face zooms",
               "remove the face zooms"),
              ("cuts", not p.cuts and len(recipe.spans) > 1, "cuts", "use a single span"),
              ("popups", not p.popups and bool(recipe.popups), "chat pop-ups", "remove the popups"),
              ("hook", not p.hook and bool(recipe.hook.strip()), "hooks", 'set "hook" to ""')]
    return [PREF_OFF.format(id=recipe.moment_id, what=what, fix=fix, rule=rule)
            for rule, bad, what, fix in broken if bad and rule not in recipe.waived]


def uncovered_problems(wd: WorkDir, what: str, spans: list[tuple[float, float]]) -> list[str]:
    """Spans outside the transcribed part of the VOD (they would have no subtitles), once prepare transcribed it."""
    from . import coverage

    if not wd.is_done("transcribe"):
        return []
    return [f"{what}: {a:g}-{b:g} s is not transcribed yet: run `uv run python -m factory cover \"<vod>\" {a:g} {b:g}`"
            for a, b in spans if not coverage.is_covered(wd, a, b)]


def recipe_problems(wd: WorkDir, recipe: Recipe) -> list[str]:
    """Everything wrong with a recipe against the VOD, the layout and the chat (empty list = fine)."""
    problems = outside_vod_problems(wd, f"recipe {recipe.moment_id}", [(sp.start, sp.end) for sp in recipe.spans])
    problems += uncovered_problems(wd, f"recipe {recipe.moment_id}", [(sp.start, sp.end) for sp in recipe.spans])
    if any(z.target == "face" for z in recipe.zooms):
        try:
            lay = load_json(Layout, wd.layout(recipe.moment_id))
        except SchemaError:  # no layout yet: the renderer reports it
            lay = None
        if lay is not None and lay.scene == "content_only":
            problems.append(ZOOM_WITHOUT_CAMERA.format(id=recipe.moment_id))
    problems += preference_problems(wd, recipe)
    if recipe.popups:
        known = {m.id for m in load_messages(wd.chat)}
        problems += [f"recipe {recipe.moment_id}: popup, unknown chat message {p.comment_id} "
                     f"(valid ids: field \"id\" of chat.json)" for p in recipe.popups if p.comment_id not in known]
    return problems
