import cv2

from conftest import PRIVATE_FIXTURES, needs_private_fixtures
from factory import layout
from factory.layout import debug_still, detect
from factory.page import LOW_CONFIDENCE
from factory.schemas import Box

pytestmark = needs_private_fixtures
FR = PRIVATE_FIXTURES / "frames"


def load(name):
    return cv2.imread(str(FR / name))


def close_box(a: Box, b: Box, tol: int) -> bool:
    return all(abs(p - q) <= tol for p, q in [(a.x, b.x), (a.y, b.y), (a.right, b.right), (a.bottom, b.bottom)])


def test_cam_content_on_test_vod_frame():
    lay = detect([load("cam_content_300.png"), load("cam_content_3600.png")], 1)
    assert lay.scene == "cam_content"
    assert close_box(lay.cam, Box(x=1474, y=24, w=432, h=252), tol=16), lay.cam
    assert lay.content.x <= 260 and lay.content.right >= 1660
    assert lay.cam in lay.exclude
    assert lay.confidence > 0.5


def test_facecam():
    lay = detect([load("facecam.png")] * 3, 1)
    assert lay.scene == "facecam"
    assert lay.face is not None


def test_no_face_falls_back():
    lay = detect([load("nocam_300.png"), load("nocam_3600.png")], 1)
    assert lay.scene == "content_only" and lay.confidence == 0.0
    assert lay.content.x <= 260


def test_debug_still_written(tmp_path):
    frame = load("cam_content_300.png")
    lay = detect([frame], 1)
    out = debug_still(frame, lay, tmp_path / "d.png")
    assert cv2.imread(str(out)).shape == frame.shape


def test_cam_right_edge_not_fooled_by_door_frame():
    # Moment 5 of the test VOD: a door frame inside the webcam is a strong vertical line.
    lay = detect([load(f"m5_{t}.png") for t in (3160, 3190, 3215)], 5)
    assert close_box(lay.cam, Box(x=1474, y=24, w=432, h=252), tol=16), lay.cam


def test_still_cartoon_face_not_taken_for_streamer():
    # Moment 2: the cartoon scene barely moves, so a drawn face is as "stable" as the real one.
    lay = detect([load(f"m2_{t}.png") for t in (407, 413, 419)], 2)
    assert lay.face.x > 1474 and lay.face.y < 276, lay.face
    assert close_box(lay.cam, Box(x=1474, y=24, w=432, h=252), tol=16), lay.cam


def test_cam_bottom_not_fooled_by_line_inside_webcam():
    lay = detect([load(f"m6_{t}.png") for t in (5752, 5770, 5788)], 6)
    assert close_box(lay.cam, Box(x=1474, y=24, w=432, h=252), tol=16), lay.cam


def test_real_moment_2_and_8_cam_boxes():
    for i in (2, 8):
        lay = detect([load(f"r{i}_{k}.png") for k in range(4)], i)
        assert close_box(lay.cam, Box(x=1474, y=24, w=432, h=252), tol=16), (i, lay.cam)


def test_weak_cam_edge_facecam_is_low_confidence(monkeypatch):
    # A small face with no clear webcam border is a guess, not a confident face-cam scene.
    real = layout._cam_box
    monkeypatch.setattr(layout, "_cam_box", lambda face, gx, gy: (real(face, gx, gy)[0], 1.0))
    lay = detect([load("cam_content_300.png"), load("cam_content_3600.png")], 1)
    assert lay.scene == "facecam"
    assert lay.confidence < LOW_CONFIDENCE


def test_big_face_facecam_stays_confident():
    assert detect([load("facecam.png")] * 3, 1).confidence >= LOW_CONFIDENCE


def test_full_screen_webcam_is_facecam():
    # Another VOD: the whole frame is the webcam, the face is ~9 % of the width; room lines must not become a cam box.
    lay = detect([load(f"fullcam_{i}.png") for i in (0, 2)], 1)
    assert lay.scene == "facecam" and lay.confidence >= LOW_CONFIDENCE


def test_cam_box_far_from_16_9_is_low_confidence():
    # Another VOD: the webcam box runs up into the chat above it.
    lay = detect([load(f"offaspect_{i}.png") for i in (0, 2)], 1)
    assert lay.scene == "cam_content" and lay.confidence < LOW_CONFIDENCE


def test_overlay_webcam_on_other_vod():
    lay = detect([load(f"overlay_{i}.png") for i in range(4)], 1)
    assert lay.scene == "cam_content" and lay.confidence >= LOW_CONFIDENCE
    assert close_box(lay.cam, Box(x=1392, y=782, w=470, h=262), tol=16), lay.cam


def test_game_character_face_loses_to_overlay_webcam():
    # Qui veut gagner des millions: a 3D character's face is bigger and scores higher than the streamer's.
    lay = detect([load(f"gameface_{i}.jpg") for i in range(2)], 1)
    assert lay.scene == "cam_content" and lay.face.x < 400, lay.face
    assert lay.cam.x < 50 and lay.cam.right < 560, lay.cam
    assert lay.confidence < LOW_CONFIDENCE  # the character's face is still a candidate: let the page flag it


def test_box_running_into_chat_is_low_confidence():
    # The box climbs into the chat above the webcam while staying close to 16:9; pictures on the page are still.
    lay = detect([load(f"chatbox_{i}.jpg") for i in range(4)], 1)
    assert lay.scene == "cam_content" and lay.face.x > 1500, lay.face
    assert lay.confidence < LOW_CONFIDENCE


def test_tiny_drawn_face_is_no_streamer():
    # "Je vais manger" break screen: a drawn face 0.6 % of the width.
    lay = detect([load("drawnface_0.jpg")], 1)
    assert lay.scene == "content_only"


def test_webcams_flush_with_the_frame_edge():
    lay = detect([load(f"flushcam_{i}.jpg") for i in range(2)], 1)
    assert close_box(lay.cam, Box(x=1414, y=796, w=506, h=284), tol=16), lay.cam
    assert lay.confidence >= LOW_CONFIDENCE
    lay = detect([load(f"cornercam_{i}.jpg") for i in range(2)], 1)
    assert close_box(lay.cam, Box(x=0, y=0, w=506, h=284), tol=16), lay.cam
    assert lay.confidence >= LOW_CONFIDENCE


def test_detection_runs_once_per_frame_and_detector_is_cached(monkeypatch):
    # _face_moves reuses the detections of _stable_faces, and the ONNX model is loaded once per frame size.
    calls = []
    real = layout._faces
    monkeypatch.setattr(layout, "_faces", lambda fr: calls.append(1) or real(fr))
    layout._detector.cache_clear()
    detect([load("facecam.png")] * 3, 1)
    assert len(calls) == 3
    detect([load("facecam.png")] * 3, 1)
    assert layout._detector.cache_info().misses == 1
