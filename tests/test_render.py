import json
from pathlib import Path

import pytest
from PIL import Image

from conftest import FIXTURES, moment_dict, recipe_dict
from factory import config
from factory.extract import extract
from factory.media import probe
from factory.paths import WorkDir
from factory.render import filter_path, render_clip, still, subtitles_filter
from factory.schemas import Box, Layout

LAYOUT = Layout(moment_id=1, scene="cam_content", cam=Box(x=1478, y=30, w=424, h=244),
                content=Box(x=240, y=0, w=1440, h=1080), exclude=[Box(x=1478, y=30, w=424, h=244)],
                face=Box(x=1563, y=98, w=86, h=121), confidence=1)


def _popup_comment_id() -> str:
    raw = json.loads((FIXTURES / "chat_sample.json").read_text(encoding="utf-8"))
    return next(c for c in raw["comments"] if c["commenter"]["name"] != "wizebot")["_id"]


@pytest.fixture
def popup_id() -> str:
    """Id of the chat comment used as a pop-up in the `wd` fixture."""
    return _popup_comment_id()


@pytest.fixture
def wd(mono_track_vod, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CLIPS_ROOT", tmp_path / "clips")
    wd = WorkDir(mono_track_vod, root=tmp_path / "work")
    wd.transcript.write_text(json.dumps({"model": "fake", "device": "cpu", "segments": [
        {"start": 2.0, "end": 4.0, "text": "salut tout le monde", "words": [
            {"start": 2.0, "end": 2.4, "word": " salut", "prob": 0.9},
            {"start": 2.5, "end": 2.9, "word": " tout", "prob": 0.9},
            {"start": 3.0, "end": 3.4, "word": " le", "prob": 0.9},
            {"start": 3.5, "end": 3.9, "word": " monde", "prob": 0.9}]}]}))
    wd.moments.write_text(json.dumps({"vod": str(mono_track_vod), "moments": [moment_dict(1, 1.0, 15.0)]}))
    (wd.layouts_dir / "1.json").write_text(LAYOUT.model_dump_json())
    raw = json.loads((FIXTURES / "chat_sample.json").read_text(encoding="utf-8"))
    wd.chat_raw.write_text(json.dumps(raw))
    c = next(c for c in raw["comments"] if c["commenter"]["name"] != "wizebot")
    wd.chat.write_text(json.dumps([{"id": c["_id"], "t": 5.0, "user": c["commenter"]["name"],
                                    "display": c["commenter"]["display_name"], "color": "#FF0000", "badges": [],
                                    "fragments": [["coucou", None]], "is_streamer": False, "body": "coucou"}]))
    return wd


def write_recipe(wd, **kw):
    r = recipe_dict(spans=[{"start": 1.0, "end": 9.0}], hook="Il a pas osé ?!", post_title="Le titre test",
                    post_description="Une description. #test")
    r.update(kw)
    (wd.recipes_dir / "1.json").write_text(json.dumps(r))


def test_extract_exact_window(mono_track_vod, tmp_path):
    out, start = extract(mono_track_vod, 8.0, 12.0, tmp_path / "e.mp4", margin=5.0)
    assert start == 3.0
    assert abs(probe(out).duration - 14.0) < 0.15


def test_extract_clamps_at_vod_start(mono_track_vod, tmp_path):
    _, start = extract(mono_track_vod, 2.0, 4.0, tmp_path / "e.mp4", margin=5.0)
    assert start == 0.0


@pytest.mark.slow
def test_render_output_format(wd):
    write_recipe(wd)
    out = render_clip(wd, 1)
    info = probe(out)
    assert (info.width, info.height) == (1080, 1920)
    assert abs(info.duration - 8.0) < 0.15
    assert out.parent == config.CLIPS_ROOT / "2026-10-20"
    assert out.name == "01_le-titre-test.mp4"
    assert out.with_suffix(".txt").read_text(encoding="utf-8").startswith("Le titre test\n\nUne description.")
    assert (out.parent / f"{out.stem}_safezone.png").exists()


@pytest.mark.slow
def test_render_with_cut_zoom_and_popup(wd, popup_id):
    write_recipe(wd, spans=[{"start": 1.0, "end": 5.0}, {"start": 8.0, "end": 12.0}],
                 zooms=[{"start": 2.0, "end": 4.0}], popups=[{"comment_id": popup_id, "at": 9.0}])
    out = render_clip(wd, 1)
    assert abs(probe(out).duration - 8.0) < 0.15


def test_render_facecam_with_zoom(wd):
    (wd.layouts_dir / "1.json").write_text(Layout(moment_id=1, scene="facecam", face=Box(x=900, y=300, w=200, h=250),
                                                  content=Box(x=0, y=0, w=1920, h=1080),
                                                  confidence=0.8).model_dump_json())
    write_recipe(wd, zooms=[{"start": 2.0, "end": 4.0}])
    out = render_clip(wd, 1)
    assert abs(probe(out).duration - 8.0) < 0.15


def test_render_rejects_unknown_popup(wd):
    from factory.render import RenderError

    write_recipe(wd, popups=[{"comment_id": "nope", "at": 5.0}])
    with pytest.raises(RenderError, match="nope"):
        render_clip(wd, 1)


def test_still_is_vertical(wd, mono_track_vod, tmp_path):
    out = still(wd.vod, LAYOUT, 5.0, tmp_path / "s.png")
    assert Image.open(out).size == (1080, 1920)


def test_zoom_switches_instantly_to_full_screen_cam():
    from factory.geometry import compose
    from factory.render import _compose_filter
    f = _compose_filter(compose(LAYOUT), "vc", [(2.0, 4.0)])
    assert f"scale={config.OUT_W}:{config.OUT_H}" in f
    assert "enable='between(t,2.000,4.000)'" in f
    assert "zoompan" not in f


def test_zoom_in_facecam_scene_cuts_to_tight_face_crop():
    from factory.geometry import compose, zoom_crop
    from factory.render import _compose_filter
    lay = Layout(moment_id=1, scene="facecam", face=Box(x=900, y=300, w=200, h=250),
                 content=Box(x=0, y=0, w=1920, h=1080), confidence=0.8)
    z = zoom_crop(compose(lay))
    f = _compose_filter(compose(lay), "vc", [(2.0, 4.0)])
    assert f"crop={z.w}:{z.h}:{z.x}:{z.y}" in f
    assert "enable='between(t,2.000,4.000)'" in f


def test_render_rejects_zoom_without_camera(wd):
    from factory.render import RenderError
    (wd.layouts_dir / "1.json").write_text(Layout(moment_id=1, scene="content_only",
                                                  content=Box(x=0, y=0, w=1920, h=1080),
                                                  confidence=0).model_dump_json())
    write_recipe(wd, zooms=[{"start": 2.0, "end": 4.0}])
    with pytest.raises(RenderError, match="zoom"):
        render_clip(wd, 1)


def test_cli_subs_lists_shown_words(wd, capsys):
    from factory.cli import main
    write_recipe(wd)
    assert main(["subs", str(wd.vod), "1"], work_root=wd.dir.parent) == 0
    out = capsys.readouterr().out
    assert "2.00:salut" in out and "3.50:monde" in out


def test_cli_check_subs_rejects_bad_file(wd, capsys):
    from factory.cli import main
    (wd.subs_dir / "1.json").write_text(json.dumps({"moment_id": 1, "fixes": [{"at": 2.0, "text": ""}]}))
    assert main(["check", "subs", str(wd.vod), "1"], work_root=wd.dir.parent) == 2


def test_render_rejects_subtitle_fix_on_missing_word(wd):
    from factory.render import RenderError
    write_recipe(wd)
    (wd.subs_dir / "1.json").write_text(json.dumps({"moment_id": 1, "fixes": [{"at": 7.0, "text": "x"}]}))
    with pytest.raises(RenderError, match="7.00"):
        render_clip(wd, 1)


def test_check_recipe_rejects_unknown_popup(wd, capsys):
    from factory.cli import main
    write_recipe(wd, popups=[{"comment_id": "nope", "at": 5.0}])
    assert main(["check", "recipe", str(wd.vod), "1"], work_root=wd.dir.parent) == 2
    assert "nope" in capsys.readouterr().err


def test_check_subs_rejects_fix_on_word_not_shown(wd, capsys):
    from factory.cli import main
    write_recipe(wd)
    (wd.subs_dir / "1.json").write_text(json.dumps({"moment_id": 1, "fixes": [{"at": 7.0, "text": "x"}]}))
    assert main(["check", "subs", str(wd.vod), "1"], work_root=wd.dir.parent) == 2
    assert "7.00" in capsys.readouterr().err


def test_render_refuses_span_past_vod_end(wd, capsys):
    from factory.cli import main
    write_recipe(wd, spans=[{"start": 1.0, "end": 9.0}, {"start": 15.0, "end": 40.0}])
    assert main(["render", str(wd.vod), "--ids", "1"], work_root=wd.dir.parent) == 2
    assert "VOD" in capsys.readouterr().err


@pytest.mark.slow
def test_render_vod_name_with_filtergraph_characters(wd, tmp_path):
    import shutil
    odd = tmp_path / "media2" / "2026-10-20_cités d'or, ep[1].mp4"
    odd.parent.mkdir()
    shutil.copy(wd.vod, odd)
    wd2 = WorkDir(odd, root=wd.dir.parent)
    shutil.copytree(wd.dir, wd2.dir, dirs_exist_ok=True)
    write_recipe(wd2)
    out = render_clip(wd2, 1)
    assert (probe(out).width, probe(out).height) == (1080, 1920)


@pytest.mark.slow
def test_still_on_720p_vod_uses_1080p_box_coordinates(tmp_path):
    from factory.media import ffmpeg
    vod = tmp_path / "2026-10-20_720.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=2", "-c:v", "libx264", "-preset", "ultrafast", vod)
    lay = Layout(moment_id=1, scene="content_only", content=Box(x=0, y=0, w=1920, h=1080), confidence=0)
    out = still(vod, lay, 1.0, tmp_path / "s.png")
    assert Image.open(out).size == (1080, 1920)


def test_cut_lines_trim_relative_to_extract_start_and_fade_at_cuts():
    from factory.render import cut_lines
    from factory.schemas import Span
    lines = cut_lines([Span(start=11.0, end=15.0), Span(start=18.0, end=20.0)], 10.0)
    assert lines[0] == "[0:v]trim=start=1.000:end=5.000,setpts=PTS-STARTPTS[v0]"
    assert "afade=t=out:st=3.970" in lines[1] and "afade=t=in" not in lines[1]
    assert "afade=t=in:st=0" in lines[3] and "afade=t=out" not in lines[3]
    assert lines[-1] == "[v0][a0][v1][a1]concat=n=2:v=1:a=1[vc0][ac]"


def test_hook_and_popup_lines_chain_labels():
    from pathlib import Path
    from factory.render import hook_lines, popup_input, popup_lines
    lines, last = hook_lines("st", 1, 40, 300, 2.5)
    assert last == "o1" and "overlay=x=40:y=300:enable='between(t,0,2.5)'" in lines[0]
    lines, last = popup_lines("o1", 2, 4.0, 3.0, 500)
    assert last == "o2" and "setpts=PTS+4.000/TB[p2]" in lines[0]
    assert "[o1][p2]overlay" in lines[1] and "y=500" in lines[1]
    assert popup_input(Path("p.png"), 3.0) == ["-loop", "1", "-t", "3.000", "-i", "p.png"]


def test_ensure_extract_reuses_covering_extract_and_redoes_short_one(wd, monkeypatch):
    from factory import render
    from factory.schemas import Span
    calls = []
    monkeypatch.setattr(render, "extract", lambda vod, a, b, out, margin: calls.append((a, b, margin)) or (out, 0.5))
    meta = wd.extracts_dir / "1.json"
    meta.write_text(json.dumps({"extract_start": 0.0, "start": 1.0, "end": 10.0}))
    assert render.ensure_extract(wd, 1, [Span(start=1.0, end=12.0)]) == 0.0 and not calls
    assert render.ensure_extract(wd, 1, [Span(start=1.0, end=16.0)]) == 0.5
    assert calls == [(1.0, 16.0, render.MARGIN)]
    meta.unlink()
    render.ensure_extract(wd, 1, [Span(start=1.0, end=5.0)])
    assert len(calls) == 2


def test_recipe_problems_collects_every_rule(wd):
    from factory.checks import recipe_problems
    from factory.schemas import Recipe
    (wd.layouts_dir / "1.json").write_text(Layout(moment_id=1, scene="content_only",
                                                  content=Box(x=0, y=0, w=1920, h=1080),
                                                  confidence=0).model_dump_json())
    write_recipe(wd, spans=[{"start": 1.0, "end": 90.0}], zooms=[{"start": 2.0, "end": 4.0}],
                 popups=[{"comment_id": "nope", "at": 5.0}])
    problems = recipe_problems(wd, Recipe.model_validate_json((wd.recipes_dir / "1.json").read_text(encoding="utf-8")))
    assert len(problems) == 3
    assert any("VOD" in p for p in problems) and any("zoom" in p for p in problems) and any("nope" in p for p in problems)


def test_recipe_problems_are_english_whatever_the_language(wd, monkeypatch):
    # Only the agents read these: they are protocol, not user-facing text.
    from factory.checks import recipe_problems
    from factory.schemas import Recipe
    monkeypatch.setenv("FACTORY_LANG", "fr")
    (wd.layouts_dir / "1.json").write_text(Layout(moment_id=1, scene="content_only",
                                                  content=Box(x=0, y=0, w=1920, h=1080),
                                                  confidence=0).model_dump_json())
    write_recipe(wd, spans=[{"start": 1.0, "end": 90.0}], zooms=[{"start": 2.0, "end": 4.0}],
                 popups=[{"comment_id": "nope", "at": 5.0}])
    problems = recipe_problems(wd, Recipe.model_validate_json((wd.recipes_dir / "1.json").read_text(encoding="utf-8")))
    text = "\n".join(problems)
    assert "is outside the VOD" in text and "zoom impossible" in text and "unknown chat message" in text
    assert "recette" not in text


def test_clip_words_groups_by_segment(wd):
    from factory.schemas import Span
    from factory.subtitles import clip_segments, clip_words
    spans = [Span(start=1.0, end=3.2)]
    assert [w.word.strip() for w in clip_words(wd, spans)] == ["salut", "tout", "le"]
    assert len(clip_segments(wd, spans)) == 1
    assert clip_segments(wd, [Span(start=10.0, end=12.0)]) == []


def test_content_zoom_magnifies_the_content_and_keeps_the_cam_band():
    from factory.geometry import compose, content_zoom_crop
    from factory.render import _compose_filter
    comp = compose(LAYOUT)
    focus = Box(x=900, y=400, w=300, h=200)
    z = content_zoom_crop(comp, focus)
    f = _compose_filter(comp, "vc", [], [(2.0, 4.0, focus)])
    assert f"crop={z.w}:{z.h}:{z.x}:{z.y}" in f
    assert "enable='between(t,2.000,4.000)'" in f
    assert "vstack" in f and f.index("overlay") < f.index("vstack")


def test_content_zoom_and_face_zoom_combine():
    from factory.geometry import compose
    from factory.render import _compose_filter
    f = _compose_filter(compose(LAYOUT), "vc", [(6.0, 7.0)], [(2.0, 4.0, Box(x=900, y=400, w=300, h=200))])
    assert "between(t,2.000,4.000)" in f and "between(t,6.000,7.000)" in f


def test_content_zoom_needs_a_focus_box_and_face_zoom_forbids_one():
    from factory.schemas import Zoom
    with pytest.raises(ValueError, match="focus"):
        Zoom(start=1, end=2, target="content")
    with pytest.raises(ValueError, match="focus"):
        Zoom(start=1, end=2, focus=Box(x=0, y=0, w=10, h=10))


def test_compose_filter_graph_is_pinned():
    # Pins the exact filtergraph so refactors of the filter builders cannot change it.
    from factory.geometry import compose
    from factory.render import _compose_filter
    focus = Box(x=900, y=400, w=300, h=200)
    f = _compose_filter(compose(LAYOUT), "vc", [(6.0, 7.0)], [(2.0, 4.0, focus), (8.0, 9.0, focus)])
    assert f == (
        "[vc]scale=1920:1080:flags=lanczos,setsar=1[src0];[src0]split=5[s0][s1][s2][s3][s4];"
        "[s0]crop=898:1080:510:0,scale=1080:1298:flags=lanczos,setsar=1[base0];"
        "[s1]crop=424:244:1478:30,scale=1080:622:flags=lanczos,setsar=1[cv];"
        "[s2]crop=300:360:900:320,scale=1080:1298:flags=lanczos,setsar=1[cz0];"
        "[base0][cz0]overlay=0:0:enable='between(t,2.000,4.000)'[base1];"
        "[s3]crop=300:360:900:320,scale=1080:1298:flags=lanczos,setsar=1[cz1];"
        "[base1][cz1]overlay=0:0:enable='between(t,8.000,9.000)'[base2];"
        "[cv][base2]vstack=2[stack];"
        "[s4]crop=138:244:1537:30,scale=1080:1920:flags=lanczos,setsar=1[zv];"
        "[stack][zv]overlay=0:0:enable='between(t,6.000,7.000)'[st]")
    assert _compose_filter(compose(LAYOUT), "0:v", []) == (
        "[0:v]scale=1920:1080:flags=lanczos,setsar=1[src0];[src0]split=2[s0][s1];"
        "[s0]crop=898:1080:510:0,scale=1080:1298:flags=lanczos,setsar=1[base0];"
        "[s1]crop=424:244:1478:30,scale=1080:622:flags=lanczos,setsar=1[cv];"
        "[cv][base0]vstack=2[stack];[stack]null[st]")


def test_zoom_expr_sums_windows():
    from factory.render import _zoom_expr
    assert _zoom_expr([]) == "0"
    assert _zoom_expr([(1, 2)]) == "between(t,1.000,2.000)"
    assert _zoom_expr([(1, 2), (3, 4), (5, 6)]) == "between(t,1.000,2.000)+between(t,3.000,4.000)+between(t,5.000,6.000)"


def test_filter_path_escapes_drive_colon():
    assert filter_path(Path("C:/Windows/Fonts")) == "C\\:/Windows/Fonts"


def test_filter_path_leaves_posix_unchanged():
    assert filter_path(Path("/mnt/c/Windows/Fonts")) == "/mnt/c/Windows/Fonts"


@pytest.mark.parametrize("fonts, expected", [
    ("C:/Windows/Fonts", "C\\:/Windows/Fonts"),
    ("/mnt/c/Windows/Fonts", "/mnt/c/Windows/Fonts"),
])
def test_subtitles_filter_quotes_fontsdir(monkeypatch, fonts, expected):
    monkeypatch.setattr(config, "FONTS_DIR", Path(fonts))
    assert subtitles_filter("v1", "a.ass") == f"[v1]subtitles=filename=a.ass:fontsdir='{expected}',format=yuv420p[vout]"


def test_render_censors_in_the_vod_language_not_the_setting(wd, monkeypatch):
    data = json.loads(wd.transcript.read_text())
    data["segments"][0]["words"][3]["word"] = " rape"
    wd.transcript.write_text(json.dumps(data))
    wd.mark_done("transcribe", source="mix", language="en")
    monkeypatch.setenv("FACTORY_LANG", "fr")
    write_recipe(wd)
    render_clip(wd, 1)
    ass = (wd.dir / "render" / "1" / "subs.ass").read_text(encoding="utf-8")
    assert "r***" in ass and "rape" not in ass


@pytest.mark.slow
def test_failed_render_keeps_current_clip(wd, monkeypatch):
    from factory import render
    from factory.media import FfmpegError
    from factory.render import RenderError
    write_recipe(wd)
    first = render_clip(wd, 1)

    def boom(*a, **kw):
        raise FfmpegError("ffmpeg", "boom")

    monkeypatch.setattr(render, "ffmpeg", boom)
    with pytest.raises(RenderError):
        render_clip(wd, 1)
    assert first.exists()
    assert not (wd.output_dir / "previous").exists()


def test_overlays_stay_out_of_bottom_cam_band():
    from factory.geometry import compose
    from factory.prefs import LayoutPrefs
    from factory.placement import place_fit
    from factory.render import overlay_bounds
    comp = compose(LAYOUT, LayoutPrefs(cam_side="bottom"))
    top, bottom, hook_pref, popup_pref = overlay_bounds(comp)
    assert bottom <= comp.cam_y
    for h in (80, 400, 1200):
        y, scale = place_fit(h, hook_pref, [config.SUB_BAND], top, bottom)
        assert y + h * scale <= comp.cam_y
    d = compose(LAYOUT)
    assert overlay_bounds(d) == (max(d.cam_out_h, config.SAFE_TOP_Y), config.SAFE_BOTTOM_Y,
                                 max(d.cam_out_h + 60, config.SAFE_TOP_Y), d.cam_out_h + 40)


def test_filter_stacks_cam_below_content():
    from factory.geometry import compose
    from factory.prefs import LayoutPrefs
    from factory.render import _compose_filter
    assert "[cv][base0]vstack" in _compose_filter(compose(LAYOUT), "vc", [])
    assert "[base0][cv]vstack" in _compose_filter(compose(LAYOUT, LayoutPrefs(cam_side="bottom")), "vc", [])


@pytest.mark.slow
def test_render_with_bottom_cam_and_preferences(wd, popup_id):
    from factory.prefs import EditingPrefs, LayoutPrefs, Preferences, SubtitlePrefs
    p = Preferences(subtitles=SubtitlePrefs(font="bebas", mode="one", y=1100),
                    layout=LayoutPrefs(cam_side="bottom", cam_height=30), editing=EditingPrefs(zoom_strength="tight"))
    wd.preferences.write_text(p.model_dump_json())
    write_recipe(wd, zooms=[{"start": 2.0, "end": 4.0}], popups=[{"comment_id": popup_id, "at": 5.0}])
    out = render_clip(wd, 1)
    assert (probe(out).width, probe(out).height) == (1080, 1920)
    graph = (wd.dir / "render" / "1" / "graph.txt").read_text()
    assert "[base0][cv]vstack" in graph
    assert "Bebas Neue" in (wd.dir / "render" / "1" / "subs.ass").read_text(encoding="utf-8")
