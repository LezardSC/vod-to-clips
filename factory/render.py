"""Vertical render with ffmpeg: layout, cuts, zooms, hook, chat pop-ups, subtitles."""

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .lang import tr
from . import chatbubble, config
from .chat import load_messages
from .checks import recipe_problems
from .extract import MARGIN, extract
from .media import FfmpegError, ffmpeg
from .output import publish
from .geometry import Composition, compose, content_zoom_crop, out_time, zoom_crop
from .paths import WorkDir
from .placement import hook_x, place_fit
from .prefs import LayoutPrefs, sub_metrics
from .schemas import Box, Layout, MomentList, Recipe, Span, SubtitleEdits, load_json
from .subtitles import clip_words, speakers_for, write_ass


class RenderError(Exception):
    pass


def filter_path(p: Path) -> str:
    """Path as an ffmpeg filter option value: forward slashes, each ':' escaped (a Windows drive letter).

    Only correct when the result is wrapped in single quotes inside the filtergraph, as `subtitles_filter` does.
    """
    return p.as_posix().replace(":", "\\:")


def subtitles_filter(last: str, ass_name: str) -> str:
    """The subtitles filter line. fontsdir is single-quoted so the backslash from filter_path survives the
    filtergraph layer and escapes the ':' for the filter's own option parser."""
    return f"[{last}]subtitles=filename={ass_name}:fontsdir='{filter_path(config.FONTS_DIR)}',format=yuv420p[vout]"


def _zoom_expr(zooms: list[tuple[float, float]]) -> str:
    """`enable` expression true inside any zoom window (a sum of 0/1 terms is non-zero iff one is on)."""
    if not zooms:
        return "0"
    return "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in zooms)


def _crop_scale(box: Box, w: int, h: int) -> str:
    return f"crop={box.w}:{box.h}:{box.x}:{box.y},scale={w}:{h}:flags=lanczos,setsar=1"


def _zoom_overlay(split: str, base: str, zoom: str, box: Box, h: int, enable: str, out: str) -> list[str]:
    """Crop `box` out of split label `split`, scale it to the output width x `h`, overlay it on `base` while `enable`."""
    return [f"{split}{_crop_scale(box, config.OUT_W, h)}[{zoom}]",
            f"[{base}][{zoom}]overlay=0:0:enable='{enable}'[{out}]"]


def _compose_filter(comp: Composition, src: str, zooms: list[tuple[float, float]],
                    content_zooms: list[tuple[float, float, Box]] = (), zoom_strength: str = "normal") -> str:
    """Filter chain from label `src` to [st] (1080x1920).

    `zooms` cut to the streamer (cam full screen, or a tight crop on the face in a facecam scene);
    `content_zooms` magnify a region of the content and leave the camera band as it is."""
    # Layout boxes are in 1920x1080 coordinates (layout.sample_frames scales to it, see config.SRC_W/SRC_H): bring any source there.
    norm = f"[{src}]scale={config.SRC_W}:{config.SRC_H}:flags=lanczos,setsar=1[src0];"
    src = "src0"
    co = comp.content_crop
    cw = config.OUT_W
    out = comp.content_out
    has_cam = comp.cam_crop is not None
    n = 2 if has_cam else 1
    n += 1 if zooms else 0
    n += len(content_zooms)
    labels = [f"[s{i}]" for i in range(n)]
    parts = [f"[{src}]split={n}" + "".join(labels)] if n > 1 else []
    it = iter(labels)
    if not has_cam:
        main = next(it) if n > 1 else f"[{src}]"
        parts.append(f"{main}{_crop_scale(co, cw, config.OUT_H)}[base0]")
    else:
        cam, ch = comp.cam_crop, comp.cam_out_h
        parts.append(f"{next(it)}{_crop_scale(co, cw, out.h)}[base0]")
        parts.append(f"{next(it)}{_crop_scale(cam, cw, ch)}[cv]")
    base = "base0"
    for i, (a, b, focus) in enumerate(content_zooms):
        z = content_zoom_crop(comp, focus)
        parts += _zoom_overlay(next(it), base, f"cz{i}", z, out.h, _zoom_expr([(a, b)]), f"base{i + 1}")
        base = f"base{i + 1}"
    if has_cam:
        pair = f"[{base}][cv]" if comp.cam_y else f"[cv][{base}]"
        parts.append(f"{pair}vstack=2[stack]")
        base = "stack"
    if not zooms:
        parts.append(f"[{base}]null[st]")
        return norm + ";".join(parts)
    # A face zoom: the streamer is what matters, so the cam takes the whole screen, cut in and out instantly
    # (in a facecam scene: a tighter crop on the face).
    z = zoom_crop(comp, zoom_strength)
    parts += _zoom_overlay(next(it), base, "zv", z, config.OUT_H, _zoom_expr(zooms), "st")
    return norm + ";".join(parts)


def overlay_bounds(comp: Composition) -> tuple[int, int, int, int]:
    """(top, bottom, hook preferred y, pop-up preferred y): the hook and the chat pop-ups stay over the content,
    inside the safe zone, never on the cam band (at the top or the bottom)."""
    area = comp.content_out
    top = max(area.y, config.SAFE_TOP_Y)
    return top, min(area.bottom, config.SAFE_BOTTOM_Y), max(area.y + 60, config.SAFE_TOP_Y), area.y + 40


def _hook_png(text: str, out: Path) -> Image.Image:
    """Render the hook box to `out`; returns the image so callers need not reopen the file."""
    font = ImageFont.truetype(str(config.SUB_FONT), config.HOOK_SIZE)
    words, lines, cur = text.split(), [], ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if cur and font.getlength(cand) > config.HOOK_MAX_W - config.HOOK_PAD_X:
            lines.append(cur)
            cur = w
        else:
            cur = cand
    lines.append(cur)
    lh = int(config.HOOK_SIZE * config.HOOK_LINE_SPACING)
    w = int(max(font.getlength(line) for line in lines)) + config.HOOK_PAD_X
    h = lh * len(lines) + config.HOOK_PAD_Y
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w - 1, h - 1), config.HOOK_RADIUS, fill=config.HOOK_BG)
    for i, line in enumerate(lines):
        d.text(((w - font.getlength(line)) / 2, config.HOOK_PAD_Y // 2 + i * lh), line, font=font,
               fill=(255, 255, 255, 255))
    img.save(out)
    return img


def _open_png(png: Path) -> Image.Image:
    img = Image.open(png)
    img.load()
    return img


def _fit_png(img: Image.Image, png: Path, scale: float, max_w: int | None = None) -> tuple[int, int]:
    """Shrink `img` (the opened `png`) by `scale` (and to `max_w` wide at most), saving over `png`; returns its size."""
    if max_w is not None:
        scale = min(scale, max_w / img.width)
    if scale < 1.0:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)
        img.save(png)
    return img.size


def _safezone(video: Path, at: float, out: Path) -> Path:
    zones = (f"drawbox=x=0:y={config.SAFE_BOTTOM_Y}:w=iw:h=ih-{config.SAFE_BOTTOM_Y}:color=red@0.35:t=fill,"
             f"drawbox=x={config.SAFE_RIGHT_X}:y={config.SAFE_RIGHT_Y}:w=iw-{config.SAFE_RIGHT_X}"
             f":h=ih-{config.SAFE_RIGHT_Y}:color=red@0.35:t=fill")
    ffmpeg("-ss", f"{at:.2f}", "-i", video, "-frames:v", "1", "-vf", zones, out)
    return out


def extract_covers(wd: WorkDir, moment_id: int, spans: list[Span]) -> bool:
    """Whether the moment's extract exists and covers the spans."""
    meta_path = wd.extract(moment_id).with_suffix(".json")
    if not meta_path.exists():
        return False
    meta = json.loads(meta_path.read_text())
    return spans[0].start >= meta["extract_start"] and spans[-1].end <= meta["end"] + MARGIN


def ensure_extract(wd: WorkDir, moment_id: int, spans: list[Span]) -> float:
    """Make sure the extract covers the spans (no metadata, or too short: extract again); returns its start."""
    ext = wd.extract(moment_id)
    if extract_covers(wd, moment_id, spans):
        return json.loads(ext.with_suffix(".json").read_text())["extract_start"]
    return extract(wd.vod, spans[0].start, spans[-1].end, ext, margin=MARGIN)[1]


def cut_lines(spans: list[Span], x0: float) -> list[str]:
    """Graph lines trimming the extract (which starts at VOD time `x0`) to the spans, with audio fades at the
    cuts, then concatenating them into [vc0] (video) and [ac] (audio)."""
    n = len(spans)
    lines = []
    for i, s in enumerate(spans):
        a, b = s.start - x0, s.end - x0
        d = b - a
        fades = []
        if i > 0:
            fades.append(f"afade=t=in:st=0:d={config.CUT_FADE}")
        if i < n - 1:
            fades.append(f"afade=t=out:st={d - config.CUT_FADE:.3f}:d={config.CUT_FADE}")
        lines.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[v{i}]")
        lines.append(f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS"
                     + ("," + ",".join(fades) if fades else "") + f"[a{i}]")
    lines.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vc0][ac]")
    return lines


def hook_lines(last: str, idx: int, x: int, y: int, duration: float) -> tuple[list[str], str]:
    """Overlay the hook (ffmpeg input `idx`) on label `last` for its first `duration` seconds."""
    return [f"[{last}][{idx}:v]overlay=x={x}:y={y}:enable='between(t,0,{duration})'[o{idx}]"], f"o{idx}"


def popup_input(png: Path, dur: float) -> list[str]:
    return ["-loop", "1", "-t", f"{dur:.3f}", "-i", str(png)]


def popup_lines(last: str, idx: int, at: float, dur: float, y: int) -> tuple[list[str], str]:
    """Fade the pop-up (ffmpeg input `idx`) in and out, shift it to output time `at` and overlay it on `last`."""
    return [f"[{idx}:v]format=rgba,fade=t=in:st=0:d={config.POPUP_FADE}:alpha=1,"
            f"fade=t=out:st={dur - config.POPUP_FADE:.3f}:d={config.POPUP_FADE}:alpha=1,setpts=PTS+{at:.3f}/TB[p{idx}]",
            f"[{last}][p{idx}]overlay=x={config.SAFE_LEFT_X}:y={y}:eof_action=pass[o{idx}]"], f"o{idx}"


def render_clip(wd: WorkDir, moment_id: int) -> Path:
    """Render one clip; validates the recipe and the subtitle edits first (RenderError on any problem)."""
    recipe = load_json(Recipe, wd.recipe(moment_id))
    lay = load_json(Layout, wd.layout(moment_id))
    moment = next(m for m in load_json(MomentList, wd.moments).moments if m.id == moment_id)
    problems = recipe_problems(wd, recipe)
    if problems:
        raise RenderError("\n".join(problems))
    spans = recipe.spans
    subs = wd.subs(moment_id)
    edits = load_json(SubtitleEdits, subs) if subs.exists() else None

    x0 = ensure_extract(wd, moment_id, spans)
    msgs = {m.id: m for m in load_messages(wd.chat)}
    tmp = wd.dir / "render" / str(moment_id)
    tmp.mkdir(parents=True, exist_ok=True)
    prefs = wd.prefs()
    comp = compose(lay, prefs.layout)
    try:
        ass = write_ass(clip_words(wd, spans), spans, tmp / "subs.ass", edits, speakers_for(wd, moment.speakers),
                        language=wd.language(), prefs=prefs.subtitles)
    except ValueError as e:
        raise RenderError(tr(f"sous-titres {moment_id} : {e} parmi les mots affichés (relancer `factory subs`)",
                                  f"subtitles {moment_id}: {e} among the displayed words (re-run `factory subs`)")) from e
    zooms = [(out_time(z.start, spans), out_time(z.end, spans)) for z in recipe.zooms if z.target == "face"]
    content_zooms = [(out_time(z.start, spans), out_time(z.end, spans), z.focus)
                     for z in recipe.zooms if z.target == "content"]

    inputs = ["-i", str(wd.extract(moment_id))]
    graph = cut_lines(spans, x0)
    graph.append(f"[vc0]fps={config.OUT_FPS}[vc]")
    graph.append(_compose_filter(comp, "vc", zooms, content_zooms, prefs.editing.zoom_strength))

    last, idx = "st", 1
    # Subtitles have priority: the hook and the pop-ups are sized first, then moved clear of their band.
    top, bottom, hook_pref, popup_pref = overlay_bounds(comp)
    taken = [sub_metrics(prefs.subtitles).band]
    hook_box = None
    if recipe.hook.strip():
        png = tmp / "hook.png"
        img = _hook_png(recipe.hook, png)
        hook_y, scale = place_fit(img.height, hook_pref, taken, top, bottom)
        hook_w, hook_h = _fit_png(img, png, scale, config.HOOK_MAX_W)
        hook_box = (hook_y, hook_y + hook_h)
        inputs += ["-i", str(png)]
        lines, last = hook_lines(last, idx, hook_x(hook_w), hook_y, recipe.hook_duration)
        graph += lines
        idx += 1
    shown: list[tuple[float, float, tuple[int, int]]] = []  # (start, end, y band) of the pop-ups placed so far
    for k, p in enumerate(recipe.popups):
        png = chatbubble.render(msgs[p.comment_id], wd.chat_raw, tmp / f"popup{k}.png")
        img = _open_png(png)
        at = out_time(p.at, spans)
        busy = list(taken)
        if hook_box and at < recipe.hook_duration:
            busy.append(hook_box)
        busy += [band for s0, s1, band in shown if at < s1 and s0 < at + p.duration]
        y, scale = place_fit(img.height, popup_pref, busy, top, bottom)
        _, ph = _fit_png(img, png, scale)
        shown.append((at, at + p.duration, (y, y + ph)))
        inputs += popup_input(png, p.duration)
        lines, last = popup_lines(last, idx, at, p.duration, y)
        graph += lines
        idx += 1
    # The ASS path is relative (ffmpeg runs in tmp): the VOD name can hold ' , [ ] that break a filtergraph.
    graph.append(subtitles_filter(last, ass.name))

    # The clip is rendered inside the work dir and only published (replacing the current one) once it is complete.
    out = tmp / "clip.mp4"
    out.unlink(missing_ok=True)
    # Debug aid: the exact filtergraph passed to ffmpeg, one filter per line (render/<id>/graph.txt).
    (tmp / "graph.txt").write_text(";\n".join(graph))
    cmd = [*inputs, "-filter_complex", ";".join(graph),
           "-map", "[vout]", "-map", "[ac]", *config.VIDEO_ARGS, *config.AUDIO_ARGS,
           "-r", str(config.OUT_FPS), "-movflags", "+faststart", str(out)]
    try:
        ffmpeg(*cmd, cwd=ass.parent)
    except FfmpegError as e:
        raise RenderError(tr(f"ffmpeg a échoué pour le clip {moment_id} : {e.stderr}",
                                  f"ffmpeg failed for clip {moment_id}: {e.stderr}")) from e
    # Kept in the work dir only, for the agents (render/<id>/safezone.png): not published.
    _safezone(out, recipe.total() / 2, tmp / "safezone.png")
    return publish(wd, moment_id, out, recipe)


def still(vod: Path, layout: Layout, t: float, out: Path, layout_prefs: LayoutPrefs = LayoutPrefs()) -> Path:
    graph = _compose_filter(compose(layout, layout_prefs), "0:v", [])
    ffmpeg("-ss", f"{t:.3f}", "-i", vod, "-frames:v", "1", "-filter_complex", graph, "-map", "[st]", out)
    return out
