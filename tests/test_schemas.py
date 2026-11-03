import json

import pytest
from pydantic import ValidationError

from conftest import moment_dict, recipe_dict
from factory.schemas import (
    Box,
    ChatPopup,
    Layout,
    Moment,
    MomentList,
    Recipe,
    SchemaError,
    Span,
    Zoom,
    load_json,
)


def moment(**kw):
    return Moment(**moment_dict(**kw))


def recipe(**kw):
    return Recipe(**recipe_dict(**kw))


def test_moment_window_over_180s_rejected():
    with pytest.raises(ValidationError, match="180"):
        moment(start=0, end=180.5)


def test_moment_window_longer_than_clip_ok():
    # The streamer can widen a moment; the recipe's cuts bring the clip under 90 s.
    assert moment(start=0, end=155).end == 155


def test_momentlist_duplicate_ids_rejected():
    with pytest.raises(ValidationError):
        MomentList(vod="v", moments=[moment(), moment()])


def test_recipe_five_spans_rejected():
    spans = [Span(start=i * 10, end=i * 10 + 5) for i in range(5)]
    with pytest.raises(ValidationError, match="spans"):
        recipe(spans=spans)


def test_recipe_total_over_90_rejected():
    with pytest.raises(ValidationError, match="90"):
        recipe(spans=[Span(start=0, end=50), Span(start=60, end=105)])


def test_recipe_overlapping_spans_rejected():
    with pytest.raises(ValidationError):
        recipe(spans=[Span(start=0, end=20), Span(start=10, end=30)])


def test_recipe_popup_outside_span_rejected():
    with pytest.raises(ValidationError):
        recipe(spans=[Span(start=0, end=10)], popups=[ChatPopup(comment_id="a", at=20)])


def test_recipe_zoom_outside_span_rejected():
    with pytest.raises(ValidationError):
        recipe(spans=[Span(start=0, end=10)], zooms=[Zoom(start=12, end=14)])


def test_zoom_inverted_rejected():
    with pytest.raises(ValidationError, match="zoom"):
        Zoom(start=14, end=12)


def test_zoom_empty_rejected():
    with pytest.raises(ValidationError, match="zoom"):
        Zoom(start=5, end=5)


@pytest.mark.parametrize("duration", [0, -1, 0.5])
def test_popup_too_short_rejected(duration):
    with pytest.raises(ValidationError, match="popup"):
        ChatPopup(comment_id="a", at=5, duration=duration)


def test_popup_min_duration_ok():
    assert ChatPopup(comment_id="a", at=5, duration=1.0).duration == 1.0


def test_layout_cam_content_requires_cam():
    with pytest.raises(ValidationError):
        Layout(moment_id=1, scene="cam_content", cam=None, face=None,
               content=Box(x=0, y=0, w=10, h=10), confidence=1)


def test_extra_fields_forbidden():
    with pytest.raises(ValidationError):
        Box(x=0, y=0, w=1, h=1, z=3)


def test_load_json_reports_readable_error(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"vod": "v", "moments": [{"id": 1, "start": 0, "end": 120}]}))
    with pytest.raises(SchemaError) as e:
        load_json(MomentList, p)
    assert "moments.0" in str(e.value)


def test_load_json_bad_json(tmp_path):
    p = tmp_path / "m.json"
    p.write_text("{nope")
    with pytest.raises(SchemaError):
        load_json(MomentList, p)


@pytest.mark.parametrize("encoding", ["utf-8", "cp1252"])
def test_load_json_accepts_utf8_and_cp1252(tmp_path, encoding):
    p = tmp_path / "m.json"
    d = moment_dict(1, hook="Les Cités d'or")
    p.write_bytes(json.dumps({"vod": "v.mp4", "moments": [d]}, ensure_ascii=False).encode(encoding))
    assert load_json(MomentList, p).moments[0].hook == "Les Cités d'or"


def test_subfix_needs_text():
    from factory.schemas import SubFix
    with pytest.raises(ValidationError):
        SubFix(at=1.0, text="")


def test_old_subs_file_loads_without_streamer():
    from factory.schemas import SubtitleEdits
    assert SubtitleEdits.model_validate({"moment_id": 1, "fixes": []}).streamer == []
