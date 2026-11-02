from factory.geometry import clip_to_vod, compose, out_time, parse_clip_time
import pytest
from factory.schemas import Box, Layout, Span

CAM = Box(x=1478, y=30, w=424, h=244)


def layout_b(**kw) -> Layout:
    base = dict(moment_id=1, scene="cam_content", cam=CAM, content=Box(x=240, y=0, w=1440, h=1080),
                exclude=[CAM], face=Box(x=1563, y=98, w=86, h=121), confidence=1)
    base.update(kw)
    return Layout(**base)


def test_compose_test_vod_layout_b():
    c = compose(layout_b())
    assert c.cam_out_h == 622
    assert c.content_out == Box(x=0, y=622, w=1080, h=1298)
    assert c.content_crop.h == 1080 and abs(c.content_crop.w / 1080 - 1080 / 1298) < 0.01
    assert c.content_crop.w % 2 == 0
    assert c.content_crop.right <= CAM.x


def test_compose_shifts_crop_away_from_exclusion():
    chat = Box(x=1300, y=280, w=400, h=400)
    c = compose(layout_b(content=Box(x=400, y=0, w=1400, h=1080), exclude=[CAM, chat]))
    assert c.content_crop.right <= chat.x
    assert c.content_crop.x >= 400


def test_compose_face_relative_to_cam():
    c = compose(layout_b())
    assert c.face_in_cam == Box(x=1563 - 1478, y=98 - 30, w=86, h=121)


def test_compose_facecam_centered_on_face():
    lay = Layout(moment_id=1, scene="facecam", face=Box(x=900, y=300, w=200, h=250),
                 content=Box(x=0, y=0, w=1920, h=1080), confidence=0.8)
    c = compose(lay)
    assert c.cam_crop is None and c.cam_out_h == 0
    assert c.content_crop.h == 1080 and c.content_crop.w == 608
    assert abs((c.content_crop.x + 304) - 1000) <= 2
    assert c.content_out == Box(x=0, y=0, w=1080, h=1920)


def test_compose_facecam_clamped_to_frame():
    lay = Layout(moment_id=1, scene="facecam", face=Box(x=1800, y=300, w=100, h=100),
                 content=Box(x=0, y=0, w=1920, h=1080), confidence=0.8)
    assert compose(lay).content_crop.right == 1920


def test_out_time_across_cut():
    spans = [Span(start=10, end=20), Span(start=30, end=40)]
    assert out_time(15, spans) == 5
    assert out_time(25, spans) is None
    assert out_time(35, spans) == 15


def test_zoom_crop_is_full_height_9_16_slice_of_cam_around_face():
    from factory.geometry import zoom_crop
    z = zoom_crop(compose(layout_b()))
    assert z.h == CAM.h and abs(z.w / z.h - 9 / 16) < 0.02 and z.w % 2 == 0
    assert CAM.x <= z.x and z.right <= CAM.right
    face_cx = 1563 + 86 / 2
    assert abs((z.x + z.w / 2) - face_cx) <= 1


def test_zoom_crop_clamped_inside_cam_when_face_at_edge():
    from factory.geometry import zoom_crop
    z = zoom_crop(compose(layout_b(face=Box(x=1880, y=98, w=20, h=30))))
    assert z.right <= CAM.right


def test_narrow_content_is_cropped_not_stretched():
    phone = Box(x=656, y=0, w=608, h=1080)  # react to a 9:16 phone video
    c = compose(layout_b(content=phone))
    a = c.content_out
    assert abs(c.content_crop.w / c.content_crop.h - a.w / a.h) < 0.01
    assert phone.x <= c.content_crop.x and c.content_crop.right <= phone.right
    assert phone.y <= c.content_crop.y and c.content_crop.bottom <= phone.bottom


def test_content_only_narrow_content_keeps_aspect():
    c = compose(layout_b(scene="content_only", cam=None, face=None, exclude=[], content=Box(x=800, y=0, w=300, h=1080)))
    assert abs(c.content_crop.w / c.content_crop.h - 1080 / 1920) < 0.01


def test_zoom_crop_facecam_is_tight_9_16_around_face():
    from factory.geometry import zoom_crop
    face = Box(x=900, y=300, w=200, h=250)
    c = compose(Layout(moment_id=1, scene="facecam", face=face, content=Box(x=0, y=0, w=1920, h=1080),
                       confidence=0.8))
    z = zoom_crop(c)
    assert z.h < c.content_crop.h and abs(z.w / z.h - 9 / 16) < 0.02 and z.w % 2 == 0
    assert z.x <= face.x and face.right <= z.right and z.y <= face.y and face.bottom <= z.bottom
    assert abs((z.x + z.w / 2) - 1000) <= 1
    assert 0 <= z.y and z.bottom <= 1080


def test_zoom_crop_facecam_clamped_to_frame():
    from factory.geometry import zoom_crop
    z = zoom_crop(compose(Layout(moment_id=1, scene="facecam", face=Box(x=1850, y=10, w=60, h=80),
                                 content=Box(x=0, y=0, w=1920, h=1080), confidence=0.8)))
    assert z.right <= 1920 and z.y >= 0


def test_zoom_crop_content_only_has_no_camera():
    import pytest
    from factory.geometry import zoom_crop
    c = compose(Layout(moment_id=1, scene="content_only", content=Box(x=0, y=0, w=1920, h=1080), confidence=0))
    with pytest.raises(ValueError):
        zoom_crop(c)


def test_content_zoom_crop_holds_the_focus_in_the_content_area_aspect():
    from factory.geometry import content_zoom_crop
    c = compose(layout_b())
    focus = Box(x=900, y=400, w=300, h=200)
    z = content_zoom_crop(c, focus)
    aspect = c.content_out.w / c.content_out.h
    assert abs(z.w / z.h - aspect) < 0.02 and z.w % 2 == 0 and z.h % 2 == 0
    assert z.x <= focus.x and z.right >= focus.right and z.y <= focus.y and z.bottom >= focus.bottom


def test_content_zoom_crop_stays_inside_the_frame():
    from factory.geometry import content_zoom_crop
    z = content_zoom_crop(compose(layout_b()), Box(x=1850, y=1040, w=60, h=40))
    assert z.x >= 0 and z.y >= 0 and z.right <= 1920 and z.bottom <= 1080


SPANS = [Span(start=100, end=110), Span(start=200, end=220)]


def test_clip_to_vod_inside_each_span():
    assert clip_to_vod(5, SPANS) == (105, 0)
    assert clip_to_vod(15, SPANS) == (205, 1)


def test_clip_to_vod_on_a_cut_is_the_later_span():
    assert clip_to_vod(10, SPANS) == (200, 1)


def test_clip_to_vod_bounds():
    assert clip_to_vod(0, SPANS) == (100, 0)
    assert clip_to_vod(30, SPANS) == (220, 1)
    assert clip_to_vod(30.01, SPANS) is None and clip_to_vod(-1, SPANS) is None


def test_clip_to_vod_inverts_out_time():
    for t in (0, 3.3, 9.99, 10.5, 29):
        assert out_time(clip_to_vod(t, SPANS)[0], SPANS) == pytest.approx(t)


def test_parse_clip_time_formats():
    assert parse_clip_time("12") == 12 and parse_clip_time("0:12.5") == 12.5 and parse_clip_time("1:02:03") == 3723
    with pytest.raises(ValueError):
        parse_clip_time("12s")


# --- Preferences: cam side, cam height, zoom strength ---

from factory.config import OUT_H, OUT_W  # noqa: E402
from factory.geometry import zoom_crop  # noqa: E402
from factory.prefs import LayoutPrefs  # noqa: E402


def inside(inner: Box, outer: Box) -> bool:
    return outer.x <= inner.x and outer.y <= inner.y and inner.right <= outer.right and inner.bottom <= outer.bottom


def test_default_prefs_unchanged():
    lay = layout_b()
    c = compose(lay, LayoutPrefs())
    assert c == compose(lay)
    assert c.cam_out_h == 622 and c.cam_y == 0 and c.cam_crop == CAM and c.cam_src == CAM
    assert c.content_out == Box(x=0, y=622, w=OUT_W, h=OUT_H - 622)


def test_cam_bottom():
    c = compose(layout_b(), LayoutPrefs(cam_side="bottom"))
    assert c.content_out.y == 0 and c.cam_y == OUT_H - c.cam_out_h and c.content_out.h == c.cam_y


@pytest.mark.parametrize("pct", [25, 45])
def test_fixed_cam_height_crops_around_the_face(pct):
    lay = layout_b()
    c = compose(lay, LayoutPrefs(cam_height=pct))
    assert c.cam_out_h == int(round(OUT_H * pct / 100 / 2)) * 2
    assert abs(c.cam_crop.w / c.cam_crop.h - OUT_W / c.cam_out_h) / (OUT_W / c.cam_out_h) < 0.01
    assert inside(c.cam_crop, CAM)
    face = lay.face
    assert c.cam_crop.x <= face.x + face.w / 2 <= c.cam_crop.right
    assert c.cam_crop.y <= face.y + face.h / 2 <= c.cam_crop.bottom
    f = c.face_in_cam
    assert (f.x, f.y) == (face.x - c.cam_crop.x, face.y - c.cam_crop.y)


def test_layout_prefs_ignored_without_cam():
    p = LayoutPrefs(cam_side="bottom", cam_height=40)
    facecam = Layout(moment_id=1, scene="facecam", face=Box(x=900, y=300, w=150, h=200),
                     content=Box(x=0, y=0, w=1920, h=1080), confidence=1)
    only = Layout(moment_id=1, scene="content_only", content=Box(x=0, y=0, w=1920, h=1080), confidence=0)
    for lay in (facecam, only):
        assert compose(lay, p) == compose(lay)


def test_tight_zoom_is_smaller_and_holds_the_face():
    facecam = Layout(moment_id=1, scene="facecam", face=Box(x=900, y=300, w=150, h=300),
                     content=Box(x=0, y=0, w=1920, h=1080), confidence=1)
    for lay in (layout_b(), facecam):
        c = compose(lay)
        normal, tight = zoom_crop(c), zoom_crop(c, "tight")
        assert tight.h < normal.h and tight.w < normal.w
        assert abs(tight.w / tight.h - OUT_W / OUT_H) < 0.01
        f = lay.face
        assert tight.x <= f.x + f.w / 2 <= tight.right and tight.y <= f.y + f.h / 2 <= tight.bottom
    assert inside(zoom_crop(compose(layout_b()), "tight"), CAM)
