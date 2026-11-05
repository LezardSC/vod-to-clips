"""Guards for revising a rendered clip: what changed since the render, and stale subtitle edits.

Output lines are machine-read by Claude (it builds its reply to the streamer from them): English, never translated.
"""

from .lang import tr
from .paths import WorkDir
from .schemas import Moment, MomentList, Recipe, SchemaError, SubtitleEdits, load_json
from .subtitles import MATCH_TOL, clip_words


def _t(x: float) -> str:
    return f"{x:.2f}"


def _delta(old: float, new: float) -> str:
    return f"{new - old:+.2f} s"


def _gaps(spans: list[dict]) -> list[tuple[float, float]]:
    return [(a["end"], b["start"]) for a, b in zip(spans, spans[1:])]


def _zooms(r: dict) -> list[str]:
    def one(z: dict) -> str:
        line = f"{_t(z['start'])}-{_t(z['end'])}"
        if z.get("target", "face") != "face":
            line += f" {z['target']}"
        if z.get("focus"):
            f = z["focus"]
            line += f" focus {f['x']},{f['y']},{f['w']},{f['h']}"
        return line

    return [one(z) for z in r.get("zooms", [])]


def recipe_changes(old: dict, new: dict) -> list[str]:
    out: list[str] = []
    os_, ns = old["spans"], new["spans"]
    if os_[0]["start"] != ns[0]["start"]:
        out.append(f"start: {_t(os_[0]['start'])} -> {_t(ns[0]['start'])} ({_delta(os_[0]['start'], ns[0]['start'])})")
    if os_[-1]["end"] != ns[-1]["end"]:
        out.append(f"end: {_t(os_[-1]['end'])} -> {_t(ns[-1]['end'])} ({_delta(os_[-1]['end'], ns[-1]['end'])})")
    og, ng = _gaps(os_), _gaps(ns)
    if len(og) != len(ng):
        out.append(f"cuts: {len(og)} -> {len(ng)}")
    else:
        for i, (a, b) in enumerate(zip(og, ng), 1):
            if a != b:
                out.append(f"cut {i}: {_t(a[0])}-{_t(a[1])} -> {_t(b[0])}-{_t(b[1])}")
    oz, nz = _zooms(old), _zooms(new)
    out += [f"zoom -{z}" for z in oz if z not in nz] + [f"zoom +{z}" for z in nz if z not in oz]
    op = {p["comment_id"]: p for p in old.get("popups", [])}
    np_ = {p["comment_id"]: p for p in new.get("popups", [])}
    out += [f"popup -{c} at {_t(p['at'])}" for c, p in op.items() if c not in np_]
    out += [f"popup +{c} at {_t(p['at'])}" for c, p in np_.items() if c not in op]
    for c in op.keys() & np_.keys():
        a, b = op[c], np_[c]
        if a["at"] != b["at"]:
            out.append(f"popup {c}: at {_t(a['at'])} -> {_t(b['at'])}")
        if a.get("duration", 4.0) != b.get("duration", 4.0):
            out.append(f"popup {c}: duration {_t(a.get('duration', 4.0))} -> {_t(b.get('duration', 4.0))}")
    if old["hook"] != new["hook"]:
        out.append(f'hook: "{old["hook"]}" -> "{new["hook"]}"')
    oh, nh = old.get("hook_duration", 3.0), new.get("hook_duration", 3.0)
    if oh != nh:
        out.append(f"hook_duration: {_t(oh)} -> {_t(nh)}")
    for k in ("post_title", "post_description"):
        if old[k] != new[k]:
            out.append(f'{k}: "{old[k]}" -> "{new[k]}"')
    return out


def subs_changes(old: dict | None, new: dict | None) -> list[str]:
    old, new = old or {}, new or {}
    out: list[str] = []
    of = {(f["at"], f["text"]) for f in old.get("fixes", [])}
    nf = {(f["at"], f["text"]) for f in new.get("fixes", [])}
    out += [f'fix -{_t(a)} "{x}"' for a, x in sorted(of - nf)] + [f'fix +{_t(a)} "{x}"' for a, x in sorted(nf - of)]
    for key in ("censor", "drop"):
        o, n = set(old.get(key, [])), set(new.get(key, []))
        out += [f"{key} -{_t(a)}" for a in sorted(o - n)] + [f"{key} +{_t(a)}" for a in sorted(n - o)]
    return out


def prune_subs(wd: WorkDir, moment_id: int) -> list[str]:
    """Remove subtitle edits pointing at words the clip no longer shows; returns one line per removed entry."""
    path = wd.subs(moment_id)
    if not path.exists():
        return []
    ml = load_json(MomentList, wd.moments)
    moment: Moment | None = next((m for m in ml.moments if m.id == moment_id), None)
    if moment is None:
        raise SchemaError(tr(f"moment {moment_id} inconnu", f"unknown moment {moment_id}"))
    recipe = load_json(Recipe, wd.recipe(moment_id))
    edits = load_json(SubtitleEdits, path)
    starts = [w.start for w in clip_words(wd, recipe.spans)]

    def shown(at: float) -> bool:
        return any(abs(s - at) <= MATCH_TOL for s in starts)

    removed: list[str] = []
    fixes = [f for f in edits.fixes if shown(f.at) or removed.append(f'fix {f.at:.2f} "{f.text}" removed')]
    censor = [a for a in edits.censor if shown(a) or removed.append(f"censor {a:.2f} removed")]
    drop = [a for a in edits.drop if shown(a) or removed.append(f"drop {a:.2f} removed")]
    voice = [v for v in edits.voice if shown(v.at) or removed.append(f"voice {v.at:.2f} removed")]
    streamer = [a for a in edits.streamer if shown(a)]  # a marker, not an edit: dropped silently with its word
    if removed or streamer != edits.streamer:
        update = {"fixes": fixes, "censor": censor, "drop": drop, "voice": voice, "streamer": streamer}
        path.write_text(edits.model_copy(update=update).model_dump_json(indent=2), encoding="utf-8")
    return removed
