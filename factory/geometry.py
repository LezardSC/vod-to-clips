"""Vertical composition geometry and source→output time mapping."""

import re
from dataclasses import dataclass
from typing import Literal

from .config import OUT_H, OUT_W, SRC_H, SRC_W
from .prefs import LayoutPrefs
from .schemas import Box, Layout, Span


@dataclass
class Composition:
    cam_crop: Box | None    # source region shown in the camera band (None for single-branch scenes)
    cam_out_h: int          # height of the camera band in the output (0 if none)
    content_crop: Box       # source region shown in the content area
    content_out: Box        # where the content goes in the 1080x1920 output
    face_in_cam: Box | None  # face position relative to cam_crop, for zoom centering
    face: Box | None = None  # face in source coordinates (facecam scene), for zoom centering
    cam_y: int = 0           # top of the camera band in the output (the band is at the top or the bottom)
    cam_src: Box | None = None  # the layout's whole cam box (zooms may use all of it)


def _even(v: float) -> int:
    return int(round(v / 2)) * 2


def _overlap(a: Box, b: Box) -> int:
    w = min(a.right, b.right) - max(a.x, b.x)
    h = min(a.bottom, b.bottom) - max(a.y, b.y)
    return max(0, w) * max(0, h)


def _centered(centre: float, size: int, lo: int, hi: int) -> int:
    """Start of a `size` long span centred on `centre`, kept inside [lo, hi]."""
    return int(round(max(lo, min(centre - size / 2, hi - size))))


def _full_height_crop(cx: float, aspect: float, lo: int = 0, hi: int | None = None,
                      top: int = 0, bottom: int | None = None) -> Box:
    """Crop of the given aspect, as tall as [top, bottom], centered on cx inside [lo, hi]; a region too narrow
    for that height gets its full width and a shorter, vertically centered crop (never stretched)."""
    hi = SRC_W if hi is None else hi
    bottom = SRC_H if bottom is None else bottom
    h = bottom - top
    w = _even(h * aspect)
    if w > hi - lo:
        w = (hi - lo) // 2 * 2
        h = min(bottom - top, _even(w / aspect))
    return Box(x=_centered(cx, w, lo, hi), y=top + (bottom - top - h) // 2, w=w, h=h)


def _face_in(face: Box | None, crop: Box) -> Box | None:
    if face is None:
        return None
    return Box(x=face.x - crop.x, y=face.y - crop.y, w=face.w, h=face.h)


def _cam_band_crop(cam: Box, face: Box | None, aspect: float) -> Box:
    """The part of the cam shown in a band of the given aspect: as wide or as tall as the cam allows, centred on
    the face (never stretched)."""
    cx = face.x + face.w / 2 if face else cam.x + cam.w / 2
    cy = face.y + face.h / 2 if face else cam.y + cam.h / 2
    if aspect > cam.w / cam.h:  # a flatter band: full width, fewer rows
        h = min(cam.h, _even(cam.w / aspect))
        return Box(x=cam.x, y=_centered(cy, h, cam.y, cam.bottom), w=cam.w, h=h)
    w = min(cam.w, _even(cam.h * aspect))
    return Box(x=_centered(cx, w, cam.x, cam.right), y=cam.y, w=w, h=cam.h)


def compose(lay: Layout, prefs: LayoutPrefs = LayoutPrefs()) -> Composition:
    """The vertical composition of a layout; `prefs` (cam side and height) only affects cam_content scenes."""
    if lay.scene == "cam_content":
        cam, content = lay.cam, lay.content
        if prefs.cam_height is None:
            cam_out_h, cam_crop = _even(OUT_W * cam.h / cam.w), cam
        else:
            cam_out_h = _even(OUT_H * prefs.cam_height / 100)
            cam_crop = _cam_band_crop(cam, lay.face, OUT_W / cam_out_h)
        bottom = prefs.cam_side == "bottom"
        area = Box(x=0, y=0 if bottom else cam_out_h, w=OUT_W, h=OUT_H - cam_out_h)
        crop_w = _even(content.h * area.w / area.h)
        if crop_w > content.w:  # narrow content (e.g. a phone video): full width, shorter crop
            crop = _full_height_crop(content.x + content.w / 2, area.w / area.h,
                                     lo=content.x, hi=content.right, top=content.y, bottom=content.bottom)
        else:
            centered = content.x + (content.w - crop_w) // 2
            candidates = range(content.x, content.right - crop_w + 1, 2)
            best = min(
                candidates,
                key=lambda x: (sum(_overlap(Box(x=x, y=content.y, w=crop_w, h=content.h), e) for e in lay.exclude),
                               abs(x - centered)),
                default=centered,
            )
            crop = Box(x=best, y=content.y, w=crop_w, h=content.h)
        return Composition(cam_crop=cam_crop, cam_out_h=cam_out_h, content_crop=crop, content_out=area,
                           face_in_cam=_face_in(lay.face, cam_crop), cam_y=OUT_H - cam_out_h if bottom else 0,
                           cam_src=cam)

    aspect = OUT_W / OUT_H
    if lay.scene == "facecam":
        cx = lay.face.x + lay.face.w / 2
        crop = _full_height_crop(cx, aspect)
    else:
        c = lay.content
        crop = _full_height_crop(c.x + c.w / 2, aspect, lo=c.x, hi=c.right, top=c.y, bottom=c.bottom)
    return Composition(cam_crop=None, cam_out_h=0, content_crop=crop,
                       content_out=Box(x=0, y=0, w=OUT_W, h=OUT_H), face_in_cam=None,
                       face=lay.face if lay.scene == "facecam" else None)


def out_time(t: float, spans: list[Span]) -> float | None:
    acc = 0.0
    for s in spans:
        if s.start <= t <= s.end:
            return acc + (t - s.start)
        acc += s.end - s.start
    return None


def parse_clip_time(s: str) -> float:
    """A time typed on a rendered clip: seconds ("12", "12.5") or clock ("0:12", "0:12.5", "1:02:03")."""
    parts = s.strip().split(":")
    if not 1 <= len(parts) <= 3 or not all(re.fullmatch(r"\d+(\.\d+)?", p) for p in parts):
        raise ValueError(f"not a clip time: {s!r}")
    if any("." in p for p in parts[:-1]):
        raise ValueError(f"not a clip time: {s!r}")
    t = 0.0
    for p in parts:
        t = t * 60 + float(p)
    return t


def clip_to_vod(t: float, spans: list[Span]) -> tuple[float, int] | None:
    """Inverse of out_time: VOD second and 0-based span index for a time on the rendered clip. A time on a cut
    belongs to the later span; the clip's very end maps to the last span's end."""
    if t < 0:
        return None
    acc = 0.0
    for i, s in enumerate(spans):
        length = s.end - s.start
        if t < acc + length:
            return s.start + (t - acc), i
        acc += length
    if spans and t <= acc:
        return spans[-1].end, len(spans) - 1
    return None


FACECAM_ZOOM_FACE_HEIGHTS = 2.0  # facecam zoom: the crop is this many face heights tall (strong zoom on the head)
FACECAM_ZOOM_FACE_HEIGHTS_TIGHT = 1.5  # "tight" zoom strength
FACECAM_ZOOM_MIN_H = 540  # never blow up less than this many source rows to the full output height
CAM_ZOOM_TIGHT = 0.7  # "tight" zoom in a cam_content scene: this share of the cam's height


def zoom_crop(comp: Composition, strength: Literal["normal", "tight"] = "normal") -> Box:
    """Source region shown full screen during a zoom: a full-height 9:16 slice of the cam around the face, or,
    when the whole picture is already the camera (facecam), a tighter 9:16 crop on the face. `tight` (the
    streamer's zoom strength) crops closer to the face."""
    cam = comp.cam_src or comp.cam_crop
    if cam is None:
        f = comp.face
        if f is None:
            raise ValueError("no camera to zoom on (content_only scene)")
        heights = FACECAM_ZOOM_FACE_HEIGHTS_TIGHT if strength == "tight" else FACECAM_ZOOM_FACE_HEIGHTS
        h = min(comp.content_crop.h, max(FACECAM_ZOOM_MIN_H, _even(f.h * heights)))
        w = _even(h * OUT_W / OUT_H)
        return Box(x=_centered(f.x + f.w / 2, w, 0, SRC_W), y=_centered(f.y + f.h / 2, h, 0, SRC_H), w=w, h=h)
    # face_in_cam is relative to the band's crop; bring it back to source coordinates.
    f = comp.face_in_cam
    band = comp.cam_crop
    cx = band.x + f.x + f.w / 2 if f else cam.x + cam.w / 2
    cy = band.y + f.y + f.h / 2 if f else cam.y + cam.h / 2
    h = _even(cam.h * CAM_ZOOM_TIGHT) if strength == "tight" else cam.h
    w = min(cam.w, _even(h * OUT_W / OUT_H))
    return Box(x=_centered(cx, w, cam.x, cam.right), y=_centered(cy, h, cam.y, cam.bottom), w=w, h=h)


def content_zoom_crop(comp: Composition, focus: Box) -> Box:
    """Source region magnified in the content area during a content zoom: the smallest crop of the content
    area's aspect that holds `focus`, centered on it and kept inside the frame (never stretched)."""
    aspect = comp.content_out.w / comp.content_out.h
    w = max(focus.w, focus.h * aspect)
    h = w / aspect
    if w > SRC_W or h > SRC_H:
        scale = min(SRC_W / w, SRC_H / h)
        w, h = w * scale, h * scale
    w, h = _even(w), _even(h)
    return Box(x=_centered(focus.x + focus.w / 2, w, 0, SRC_W), y=_centered(focus.y + focus.h / 2, h, 0, SRC_H),
               w=w, h=h)
