"""Per-moment layout detection: where the webcam, the content and the overlays are."""

import hashlib
import urllib.request
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from . import config
from .media import ffmpeg
from .schemas import Box, Layout

YUNET_URL = ("https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/"
             "face_detection_yunet_2023mar.onnx")
YUNET_SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"  # same pin as the CI workflows
FACECAM_MIN_FACE_RATIO = 0.075  # full-screen webcams: 0.084-0.107 of the width; overlay webcams: <= 0.04
STILL_FACE = 5.0  # mean grey change of a face box between frames: pictures 2.9, real and animated faces >= 7.7
MIN_FACE_RATIO = 0.015  # smallest real webcam face seen: 0.022 of the width; drawn faces on break screens: ~0.006
SEARCH = 500
BLACK = 20
FACE_SCORE = 0.7  # minimum detector confidence for a face
SAME_FACE_SIZE = 3 / 2  # detections of one face differ in width by less than this factor
SAME_FACE_DIST = 0.6  # ... and in centre by less than this fraction of the face size
NEAR_FRAC = 0.4  # an edge line counts when it is at least this fraction of the strongest one
LINE_WINDOW = 3  # _best_line refines the nearest line to the strongest one within this many pixels
BAND_OFFSET = 8  # the webcam top/bottom edge profile skips this many pixels inside the side lines
CAM_ASPECT = 16 / 9
ASPECT_TOL = 0.3  # |log(aspect / 16:9)| accepted as a webcam shape
ASPECT_SCALE = 0.05  # strength is discounted by exp(-err / scale)
PAD = 4  # the box starts this far inside the border line
ASPECT_SURE = 0.15  # every box found further than this from 16:9 was wrong (other VODs: chat or room lines)
CAM_FACE_MAX = 9.0  # webcam box width / face width: 6.7-8.4 on real overlays, 10 when the box ran into the chat
BIG_CAM_AREA = 0.6  # a "webcam" box covering more of the frame than this is the whole screen
MIN_STRENGTH = 2.0  # mean edge strength below which the webcam border is only a guess
STRENGTH_RANGE = 4.0  # strength span (above MIN_STRENGTH) over which confidence grows from BASE to 1
BASE_CONFIDENCE = 0.5
CONF_FACECAM = 0.8  # big face, standing still
CONF_DOUBTFUL = 0.4  # big face that moves, or a webcam box the page should double-check
CONF_GUESS = 0.3  # small face without a clear webcam border
FACE_MOVE_FRAC = 0.15  # the face centre travels more than this fraction of the width: it moves around


def ensure_model() -> Path:
    """The face detection model, downloaded on first use (installs bundle it) and checked against its pinned hash."""
    path = config.MODELS_DIR / "face_detection_yunet_2023mar.onnx"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        try:
            urllib.request.urlretrieve(YUNET_URL, part)
            digest = hashlib.sha256(part.read_bytes()).hexdigest()
            if digest != YUNET_SHA256:
                raise RuntimeError(f"{YUNET_URL}: sha256 {digest}, expected {YUNET_SHA256}")
            part.replace(path)
        finally:
            part.unlink(missing_ok=True)
    return path


def sample_frames(vod: Path, start: float, end: float, n: int = 8) -> list[np.ndarray]:
    frames = []
    for i in range(n):
        t = start + (end - start) * (i + 0.5) / n
        raw = ffmpeg("-ss", f"{t:.3f}", "-i", vod, "-frames:v", "1",
                     "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{config.SRC_W}x{config.SRC_H}", "-",
                     capture=True)
        if len(raw) == config.SRC_W * config.SRC_H * 3:
            frames.append(np.frombuffer(raw, np.uint8).reshape(config.SRC_H, config.SRC_W, 3).copy())
    return frames


@lru_cache(maxsize=4)
def _detector(w: int, h: int):
    return cv2.FaceDetectorYN.create(str(ensure_model()), "", (w, h), score_threshold=FACE_SCORE)


def _faces(frame: np.ndarray) -> list[tuple[Box, float]]:
    h, w = frame.shape[:2]
    _, found = _detector(w, h).detect(frame)
    if found is None:
        return []
    return [(Box(x=int(f[0]), y=int(f[1]), w=int(f[2]), h=int(f[3])), float(f[14])) for f in found
            if f[2] >= MIN_FACE_RATIO * w]


def _stable_faces(frames: list[np.ndarray]) -> tuple[list[Box], list[list[tuple[Box, float]]]]:
    """Faces that show up at the same place in most frames, best first (cartoon faces move around).

    Also returns the raw detections of every frame, so callers need not detect again."""
    detections = [_faces(fr) for fr in frames]
    hits: list[list[tuple[Box, float]]] = []
    for found in detections:
        for box, score in found:
            cx, cy = box.x + box.w / 2, box.y + box.h / 2
            for group in hits:
                g = group[0][0]
                same_size = 1 / SAME_FACE_SIZE < box.w / g.w < SAME_FACE_SIZE
                if (same_size and abs(cx - (g.x + g.w / 2)) < g.w * SAME_FACE_DIST
                        and abs(cy - (g.y + g.h / 2)) < g.h * SAME_FACE_DIST):
                    group.append((box, score))
                    break
            else:
                hits.append([(box, score)])
    if not hits:
        return [], detections
    # A still cartoon scene or a picture on a web page keeps drawn faces unchanged; a real person always moves a little.
    most = max(len(g) for g in hits)
    grey = np.stack([cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY).astype(np.int16) for fr in frames])

    def rank(g):
        x, y, bw, bh = np.median([[b.x, b.y, b.w, b.h] for b, _ in g], axis=0).astype(int)
        change = float(np.abs(np.diff(grey[:, y:y + bh, x:x + bw], axis=0)).mean()) if len(frames) > 1 else 0.0
        alive = len(g) < 2 or change >= STILL_FACE
        return alive, float(np.mean([s for _, s in g]))

    # Faces absent from at least half the frames are passing content, not a webcam.
    kept = [g for g in hits if len(g) >= most - 1 and (len(g) * 2 > len(frames) or len(frames) == 1)]
    if not kept:
        return [], detections
    ranked = sorted(((g, rank(g)) for g in kept), key=lambda p: p[1], reverse=True)
    # Several live faces (a webcam and a 3D game character) are all candidates; still ones only stand in.
    ranked = [g for g, r in ranked if r[0] == ranked[0][1][0]]
    meds = [np.median([[b.x, b.y, b.w, b.h] for b, _ in g], axis=0).astype(int) for g in ranked]
    return [Box(x=int(m[0]), y=int(m[1]), w=int(m[2]), h=int(m[3])) for m in meds], detections


def _static_edges(frames: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """|d/dx| and |d/dy| that persist in every frame (minimum over frames)."""
    gx = gy = None
    for fr in frames:
        g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY).astype(np.float32)
        ax = np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3))
        ay = np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
        gx = ax if gx is None else np.minimum(gx, ax)
        gy = ay if gy is None else np.minimum(gy, ay)
    return gx, gy


def _segment(profile: np.ndarray, lo: int, hi: int) -> tuple[int, np.ndarray | None]:
    """The part of an edge profile between lo and hi, clamped to it; None when it is empty."""
    lo, hi = max(lo, 0), min(hi, len(profile) - 1)
    return lo, (profile[lo:hi + 1] if hi > lo else None)


def _best_line(profile: np.ndarray, lo: int, hi: int, outward_up: bool, far_end: int) -> int:
    """Nearest strong edge line moving away from the face (overlays below/beside the cam can be stronger)."""
    lo, seg = _segment(profile, lo, hi)
    if seg is None:
        return far_end
    order = range(len(seg)) if outward_up else range(len(seg) - 1, -1, -1)
    thr = NEAR_FRAC * seg.max()
    i = next(j for j in order if seg[j] >= thr)
    a, b = max(0, i - LINE_WINDOW), min(len(seg), i + LINE_WINDOW + 1)
    return lo + a + int(np.argmax(seg[a:b]))


def _candidates(profile: np.ndarray, lo: int, hi: int) -> list[tuple[int, float]]:
    """Local maxima of an edge profile that are at least NEAR_FRAC of the strongest one."""
    lo, seg = _segment(profile, lo, hi)
    if seg is None:
        return []
    thr, med = NEAR_FRAC * seg.max(), np.median(seg) + 1e-6
    out = []
    for i in range(len(seg)):
        a, b = max(0, i - 5), min(len(seg), i + 6)
        if seg[i] >= thr and seg[i] == seg[a:b].max():
            out.append((lo + i, float(seg[i] / med)))
    return out


def _with_frame_edge(cands: list[tuple[int, float]], reaches: bool, pos: int) -> list[tuple[int, float]]:
    """A webcam flush with the frame has no drawn border there: the frame edge counts as its strongest line."""
    if not reaches:
        return cands
    return cands + [(pos, max((s for _, s in cands), default=1.0))]


def _aspect_err(w: int, h: int) -> float:
    return abs(float(np.log(w / max(1, h) / CAM_ASPECT)))


def _webcam_shaped(cam: Box, face: Box) -> bool:
    return _aspect_err(cam.w, cam.h) <= ASPECT_SURE and cam.w / face.w <= CAM_FACE_MAX


def _cam_box(face: Box, gx: np.ndarray, gy: np.ndarray) -> tuple[Box, float]:
    h, w = gx.shape
    y0, y1 = max(0, face.y - face.h), min(h, face.bottom + face.h)
    colp = gx[y0:y1].mean(axis=0)
    # Lines inside the webcam picture (door frames, desk, shoulders) and chat lines next to it can be as
    # strong as the overlay border. Take every strong candidate per side and keep the strongest box whose
    # shape is close to a 16:9 webcam.
    left0 = _best_line(colp, face.x - SEARCH, face.x - face.w // 2, False, 0)
    right0 = _best_line(colp, face.right + face.w // 2, face.right + SEARCH, True, w - 1)
    rowp = gy[:, left0 + BAND_OFFSET:max(left0 + BAND_OFFSET + 1, right0 - BAND_OFFSET)].mean(axis=1)
    lefts = _with_frame_edge(_candidates(colp, face.x - SEARCH, face.x - face.w // 2),
                             face.x - SEARCH <= 0, -PAD) or [(left0, 0.0)]
    rights = _with_frame_edge(_candidates(colp, face.right + face.w // 2, face.right + SEARCH),
                              face.right + SEARCH >= w - 1, w + PAD) or [(right0, 0.0)]
    tops = _with_frame_edge(_candidates(rowp, face.y - SEARCH, face.y - face.h // 3),
                            face.y - SEARCH <= 0, -PAD) or [(0, 0.0)]
    bottoms = _with_frame_edge(_candidates(rowp, face.bottom + face.h // 3, face.bottom + SEARCH),
                               face.bottom + SEARCH >= h - 1, h + PAD) or [(h - 1, 0.0)]

    def aspect_err(c) -> float:
        (l, _), (r, _), (t, _), (b, _) = c
        return _aspect_err(r - l, b - t)

    combos = [(lc, rc, tc, bc) for lc in lefts for rc in rights for tc in tops for bc in bottoms]
    plausible = [c for c in combos if aspect_err(c) <= ASPECT_TOL]
    if plausible:
        best = max(plausible, key=lambda c: sum(s for _, s in c) * np.exp(-aspect_err(c) / ASPECT_SCALE))
    else:
        best = min(combos, key=aspect_err)
    (left, sl), (right, sr), (top, st), (bottom, sb) = best
    strength = float(np.mean([sl, sr, st, sb]))
    box = Box(x=left + PAD, y=top + PAD, w=right - left - 2 * PAD, h=bottom - top - 2 * PAD)
    return box, strength


def _content_box(frames: list[np.ndarray], cam: Box | None) -> Box:
    bright = np.max([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames], axis=0) > BLACK
    if cam is not None:
        bright[cam.y:cam.bottom, cam.x:cam.right] = False
    cols = np.flatnonzero(bright.mean(axis=0) > 0.5)
    rows = np.flatnonzero(bright.mean(axis=1) > 0.3)
    h, w = bright.shape
    if cols.size == 0 or rows.size == 0:
        return Box(x=0, y=0, w=w, h=h)
    return Box(x=int(cols[0]), y=int(rows[0]), w=int(cols[-1] - cols[0] + 1), h=int(rows[-1] - rows[0] + 1))


def detect(frames: list[np.ndarray], moment_id: int) -> Layout:
    h, w = frames[0].shape[:2]
    faces, detections = _stable_faces(frames)
    if not faces:
        return Layout(moment_id=moment_id, scene="content_only", content=_content_box(frames, None), confidence=0.0)
    gx, gy = _static_edges(frames)
    found = [(f, *_cam_box(f, gx, gy)) for f in faces]

    def pick(c) -> tuple[bool, int]:
        f, box, _ = c
        if f.w / w >= FACECAM_MIN_FACE_RATIO:
            return False, 0
        # A webcam box has a webcam shape, and an overlay webcam sits against the frame border; faces in the
        # content (game characters) sit in the middle.
        return not _webcam_shaped(box, f), min(box.x, box.y, w - box.right, h - box.bottom)

    face, cam, strength = min(found, key=pick)
    cam_area = cam.w * cam.h / (w * h)
    big_face = face.w / w >= FACECAM_MIN_FACE_RATIO or cam_area > BIG_CAM_AREA
    if big_face or strength < MIN_STRENGTH:
        moves = len(frames) > 1 and _face_moves(detections, w)
        # A small face without a clear webcam border is only a fallback guess: let the page flag it.
        confidence = CONF_FACECAM if big_face and not moves else CONF_DOUBTFUL if big_face else CONF_GUESS
        return Layout(moment_id=moment_id, scene="facecam", face=face,
                      content=Box(x=0, y=0, w=w, h=h), confidence=confidence)
    content = _content_box(frames, cam)
    confidence = float(min(1.0, (strength - MIN_STRENGTH) / STRENGTH_RANGE + BASE_CONFIDENCE))
    # Another live face outside this webcam (a game character) could be the streamer: let the page flag it.
    ambiguous = any(not cam.x <= f.x + f.w / 2 <= cam.right or not cam.y <= f.y + f.h / 2 <= cam.bottom
                    for f in faces)
    if ambiguous or not _webcam_shaped(cam, face):
        confidence = min(confidence, CONF_DOUBTFUL)
    return Layout(moment_id=moment_id, scene="cam_content", cam=cam, face=face, content=content,
                  exclude=[cam], confidence=confidence)


def _face_moves(detections: list[list[tuple[Box, float]]], w: int) -> bool:
    """Whether the first face found in each frame travels across the screen."""
    xs = [b.x + b.w / 2 for found in detections for b, _ in found[:1]]
    return bool(xs) and (max(xs) - min(xs)) > FACE_MOVE_FRAC * w


def debug_still(frame: np.ndarray, lay: Layout, out: Path) -> Path:
    img = frame.copy()
    for box, color, label in [(lay.content, (255, 128, 0), "content"), (lay.cam, (0, 220, 0), "camera"),
                              (lay.face, (0, 220, 255), "face")] + [(b, (0, 0, 255), "exclude") for b in lay.exclude]:
        if box is None:
            continue
        cv2.rectangle(img, (box.x, box.y), (box.right, box.bottom), color, 4)
        cv2.putText(img, label, (box.x + 6, box.y + 34), cv2.FONT_HERSHEY_SIMPLEX, 1.1, color, 3)
    cv2.putText(img, f"scene={lay.scene} confidence={lay.confidence:.2f}", (20, img.shape[0] - 24),
                cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 3)
    cv2.imwrite(str(out), img)
    return out
