"""Local validation page: one card per proposed moment."""

import hashlib
import html
import json
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import TypedDict

from . import prefs, prepare
from .lang import lang, tr
from .media import ffmpeg
from .paths import WorkDir, native_path, open_path
from .render import still
from .schemas import Layout, MomentList, load_json
from .timeline import fmt

TYPE_FR = {"joke_pause": "Pause blague", "big_reaction": "Grosse réaction", "personal": "Moment perso",
           "gameplay": "Gameplay", "other": "Autre"}
TYPE_EN = {"joke_pause": "Joke pause", "big_reaction": "Big reaction", "personal": "Personal moment",
           "gameplay": "Gameplay", "other": "Other"}


def type_label(moment_type: str) -> str:
    return (TYPE_EN if lang() == "en" else TYPE_FR).get(moment_type, moment_type)


def no_moments() -> str:
    return tr("Aucun moment n'a passé la barre de qualité pour cette VOD.", "No moment cleared the quality bar for this VOD.")


LOW_CONFIDENCE = 0.5

CSS = """
:root{--bg:#f6f6f8;--card:#fff;--ink:#18181b;--muted:#6b6b76;--line:#e4e4e9;--accent:#9147ff;--warn:#d93025}
@media (prefers-color-scheme:dark){:root{--bg:#0e0e10;--card:#18181b;--ink:#efeff1;--muted:#a0a0ab;--line:#2e2e35;--accent:#a970ff;--warn:#ff6b5e}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
header{padding:24px 16px 8px;max-width:1100px;margin:auto}h1{margin:0 0 4px;font-size:24px}header p{margin:0;color:var(--muted)}
main{max-width:1100px;margin:auto;padding:16px;display:grid;gap:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;display:grid;gap:16px;grid-template-columns:1fr 200px}
@media (max-width:720px){.card{grid-template-columns:1fr}}
.head{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}.num{font-size:28px;font-weight:800;color:var(--accent)}
.tag{font-size:13px;padding:2px 8px;border-radius:99px;border:1px solid var(--line);color:var(--muted)}
.warn{font-size:13px;padding:2px 8px;border-radius:99px;background:var(--warn);color:#fff;font-weight:600}
.hook{font-weight:700;font-size:18px;margin:6px 0}.summary{margin:0 0 8px}
video{width:100%;border-radius:10px;background:#000}.still img{width:100%;border-radius:10px;border:1px solid var(--line)}
.still a{font-size:13px;color:var(--muted)}blockquote{margin:8px 0 0;padding:8px 12px;border-left:3px solid var(--accent);color:var(--muted);font-size:14px;white-space:pre-wrap}
.empty{text-align:center;padding:48px 16px;color:var(--muted)}
"""


def _preview(vod: Path, start: float, end: float, out: Path) -> None:
    ffmpeg("-ss", f"{start:.3f}", "-i", vod, "-t", f"{end - start:.3f}",
           "-map", "0:v:0", "-map", "0:a:0", "-vf", "scale=640:-2", "-c:v", "libx264", "-crf", "32",
           "-preset", "veryfast", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", out)


def _replacing(out: Path, make: Callable[[Path], None]) -> None:
    """`make(path)` writes the new file next to `out`, which it replaces once complete: a failure leaves `out` whole."""
    tmp = out.with_name(f".{out.stem}.tmp{out.suffix}")
    try:
        make(tmp)
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)


def _fresh(out: Path, key) -> bool:
    """True when `out` exists and its side file `<out>.src.json` records the same key (ids are reused across runs)."""
    src = out.with_suffix(".src.json")
    try:
        return out.exists() and json.loads(src.read_text()) == key
    except (OSError, ValueError):
        return False


def _stamp(out: Path, key) -> None:
    out.with_suffix(".src.json").write_text(json.dumps(key))


def _twitch_offset(wd: WorkDir) -> float | None:
    """Twitch time - local time, when the chat was aligned and the file is actually shifted."""
    c = prepare.chat_status(wd)
    off = c.get("offset")
    return off if off is not None and abs(off) >= 1 else None


def _when(t: float, offset: float | None) -> str:
    return fmt(t) if offset is None else tr(f"fichier {fmt(t)} · live {fmt(max(0.0, t + offset))}", f"file {fmt(t)} · live {fmt(max(0.0, t + offset))}")


def _card(m: dict) -> str:
    e = html.escape
    warn = f'<span class="warn">{tr("Disposition à vérifier", "Check the layout")}</span>' if m["low_confidence"] else ""
    debug = f'<a href="stills/{m["id"]}_debug.png">{tr("voir la détection", "see the detection")}</a>' if m["still"] else ""
    return f"""<section class="card" id="m{m["id"]}">
<div><div class="head"><span class="num">{m["id"]}</span><span class="tag">{e(m["type_label"])}</span>
<span class="tag">{m["when"]} · {m["end"] - m["start"]:.0f} s</span>{warn}</div>
<p class="hook">{tr("« ", "“")}{e(m["hook"])}{tr(" »", "”")}</p><p class="summary">{e(m["summary"])}</p>
<video controls preload="metadata" src="previews/{m["id"]}.mp4"></video>
<blockquote>{e(m["excerpt"])}</blockquote></div>
<div class="still"><img src="stills/{m["id"]}.png" alt="{tr("Rendu vertical du moment", "Vertical render of moment")} {m["id"]}">{debug}</div>
</section>"""


def collect(wd: WorkDir, progress: Callable[[int, int], None] | None = None,
            only: int | None = None) -> tuple[float | None, list[dict]]:
    """Make the previews and stills under <output_dir>/_validation; one dict per moment, file fields as Paths.

    `progress(index, total)` is called (1-based) before each moment's files are made. `only`: just that moment.
    """
    ml = load_json(MomentList, wd.moments)
    moments = [m for m in ml.moments if only is None or m.id == only]
    root = wd.output_dir / "_validation"
    (root / "previews").mkdir(parents=True, exist_ok=True)
    (root / "stills").mkdir(exist_ok=True)
    offset = _twitch_offset(wd)
    items = []
    layout_prefs = prefs.current().layout
    for n, m in enumerate(moments, 1):
        if progress:
            progress(n, len(moments))
        lay_path = wd.layout(m.id)
        lay = load_json(Layout, lay_path) if lay_path.exists() else None
        window = {"start": m.start, "end": m.end}
        prev = root / "previews" / f"{m.id}.mp4"
        if not _fresh(prev, window):
            _replacing(prev, lambda path: _preview(wd.vod, m.start, m.end, path))
            _stamp(prev, window)
        png = dbg_out = None
        if lay:
            png = root / "stills" / f"{m.id}.png"
            # Editing has not started: the still shows the preferences set now (cam side and height).
            key = {**window, "layout": hashlib.sha256(lay_path.read_bytes()).hexdigest(),
                   "prefs": layout_prefs.model_dump()}
            if not _fresh(png, key):
                _replacing(png, lambda path: still(wd.vod, lay, (m.start + m.end) / 2, path, layout_prefs))
                _stamp(png, key)
            dbg = wd.layout_debug(m.id)
            if dbg.exists():
                dbg_out = root / "stills" / f"{m.id}_debug.png"
                shutil.copy(dbg, dbg_out)
        items.append({"id": m.id, "type": m.type, "type_label": type_label(m.type), "hook": m.hook,
                      "summary": m.summary, "excerpt": m.excerpt, "start": m.start, "end": m.end,
                      "when": _when(m.start, offset),
                      "low_confidence": lay is None or lay.confidence < LOW_CONFIDENCE,
                      "preview": prev, "still": png, "debug": dbg_out})
    return offset, items


class MomentAssets(TypedDict):
    id: int
    type: str
    type_label: str
    hook: str
    summary: str
    excerpt: str
    start: float
    end: float
    when: str
    low_confidence: bool
    preview: str
    still: str | None
    debug: str | None


class MomentsPayload(TypedDict):
    vod: str
    offset: float | None
    moments: list[MomentAssets]


FILE_FIELDS = ("preview", "still", "debug")


def build_assets(wd: WorkDir, progress: Callable[[int, int], None] | None = None,
                 only: int | None = None) -> MomentsPayload:
    """Everything the validation page shows, as JSON-ready data.

    The three file fields (preview, still, debug) are absolute native paths (`native_path`); `vod` is the
    path as given to the CLI, not converted. `progress(index, total)` reports each moment being made. `only`: just
    that moment.
    """
    offset, items = collect(wd, progress, only)
    moments = []
    for it in items:
        moment = dict(it)
        for key in FILE_FIELDS:
            moment[key] = native_path(it[key]) if it[key] else None
        moments.append(moment)
    return {"vod": str(wd.vod), "offset": offset, "moments": moments}  # type: ignore[typeddict-item]


def build(wd: WorkDir) -> Path:
    offset, items = collect(wd)
    root = wd.output_dir / "_validation"
    cards = [_card(it) for it in items]
    body = "\n".join(cards) or f'<p class="empty">{no_moments()}</p>'
    n = len(items)
    offset_note = ("" if offset is None else
              "<p>" + tr(
                  f"Ce fichier est décalé de {fmt(abs(offset))} par rapport au live Twitch : chaque moment donne "
                  "l'heure du fichier et celle du live. Pour proposer un autre moment, précise le repère.",
                  f"This file is shifted by {fmt(abs(offset))} from the Twitch live: each moment gives the file time "
                  "and the live time. To suggest another moment, say which one you mean.") + "</p>")
    page = f"""<!doctype html><html lang="{lang()}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{tr("Validation des clips", "Clip validation")}</title>
<style>{CSS}</style></head><body>
<header><h1>{tr("Moments proposés", "Proposed moments")} — {html.escape(wd.vod.name)}</h1>
<p>{n} {tr("moment(s). Réponds dans Claude : quels numéros garder, et les ajustements éventuels.", "moment(s). Answer in Claude: which numbers to keep, and any adjustments.")}</p>{offset_note}</header>
<main>{body}</main></body></html>"""
    out = root / "index.html"
    out.write_text(page, encoding="utf-8")
    return out


def open_in_browser(path: Path) -> None:
    open_path(path)
