import json
from pathlib import Path

import pytest

from conftest import FIXTURES, moment_dict, recipe_dict
from factory import config
from factory.chat import ChatMessage
from factory.cli import main
from factory.demo import DemoError, render_demo, showcase_recipe, snapshot
from factory.extract import extract
from factory.paths import DemoWorkDir, WorkDir
from factory.render import extract_covers
from factory.schemas import Box, Layout, Moment, Recipe, Span, load_json

LAYOUT = Layout(moment_id=1, scene="cam_content", cam=Box(x=1478, y=30, w=424, h=244),
                content=Box(x=240, y=0, w=1440, h=1080), exclude=[Box(x=1478, y=30, w=424, h=244)],
                face=Box(x=1563, y=98, w=86, h=121), confidence=1)


def msg_dict(comment_id: str, t: float) -> dict:
    return {"id": comment_id, "t": t, "user": "viewer", "display": "Viewer", "color": "#FF0000", "badges": [],
            "fragments": [["coucou", None]], "is_streamer": False, "body": "coucou"}


def msg(comment_id: str, t: float) -> ChatMessage:
    return ChatMessage.from_dict(msg_dict(comment_id, t))


@pytest.fixture
def src_wd(mono_track_vod, tmp_path, monkeypatch):
    """A real-looking cache: two moments, a recipe and extract for moment 1, chat in moment 2."""
    monkeypatch.setattr(config, "CLIPS_ROOT", tmp_path / "clips")
    monkeypatch.setattr(config, "WORK_ROOT", tmp_path / "work")
    wd = WorkDir(mono_track_vod, root=config.WORK_ROOT)
    wd.moments.write_text(json.dumps({"vod": str(mono_track_vod),
                                      "moments": [moment_dict(1, 1.0, 8.0), moment_dict(2, 10.0, 18.0)]}))
    for i in (1, 2):
        wd.layout(i).write_text(LAYOUT.model_copy(update={"moment_id": i}).model_dump_json())
    raw = json.loads((FIXTURES / "chat_sample.json").read_text(encoding="utf-8"))
    wd.chat_raw.write_text(json.dumps(raw))
    c = next(c for c in raw["comments"] if c["commenter"]["name"] != "wizebot")
    wd.chat.write_text(json.dumps([msg_dict(c["_id"], 12.0)]))
    wd.transcript.write_text(json.dumps({"model": "fake", "device": "cpu", "segments": [
        {"start": 2.0, "end": 4.0, "text": "salut tout le monde", "words": [
            {"start": 2.0, "end": 2.4, "word": " salut", "prob": 0.9},
            {"start": 2.5, "end": 2.9, "word": " tout", "prob": 0.9}]}]}))
    wd.mark_done("transcribe", source="mix")
    wd.info.write_text(json.dumps({"duration": 20.0, "width": 1920, "height": 1080, "fps": 30.0, "audio_streams": 1}))
    wd.recipe(1).write_text(json.dumps(recipe_dict(spans=[{"start": 1.0, "end": 8.0}])))
    extract(mono_track_vod, 1.0, 8.0, wd.extract(1))
    wd.audio_mix.write_bytes(b"heavy")
    (wd.timeline_dir / "chunk_01.md").write_text("timeline")
    return wd


def test_demo_workdir_uses_its_folder_and_never_the_clips_root(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CLIPS_ROOT", tmp_path / "clips")
    wd = DemoWorkDir(tmp_path / "demo")
    assert wd.dir == tmp_path / "demo"
    assert wd.output_dir == tmp_path / "demo" / "out"
    assert wd.recipe(2) == tmp_path / "demo" / "recipes" / "2.json"
    assert not (tmp_path / "demo" / "source.json").exists()
    assert not (tmp_path / "clips").exists()


def test_demo_workdir_keeps_a_given_vod(tmp_path, mono_track_vod):
    assert DemoWorkDir(tmp_path / "demo", vod=mono_track_vod).vod == mono_track_vod


def test_extract_covers(tmp_path):
    wd = DemoWorkDir(tmp_path / "demo")
    spans = [Span(start=10, end=20)]
    assert not extract_covers(wd, 1, spans)
    (wd.extracts_dir / "1.json").write_text(json.dumps({"extract_start": 9.0, "end": 20.0}))
    assert extract_covers(wd, 1, spans)
    assert not extract_covers(wd, 1, [Span(start=10, end=40)])


def test_showcase_recipe_uses_chat_and_a_content_zoom():
    r = showcase_recipe(Moment(**moment_dict(2, 10.0, 18.0)),
                        [msg("a", 12.0), msg("b", 13.0), msg("c", 14.0), msg("z", 30.0)], LAYOUT)
    assert [p.comment_id for p in r.popups] == ["a", "b"]
    assert [(z.target, z.focus) for z in r.zooms] == [("content", LAYOUT.content)]
    assert r.spans[0].start == 10.0 and r.spans[0].end == 18.0


def test_showcase_recipe_none_without_chat():
    assert showcase_recipe(Moment(**moment_dict(2, 10.0, 18.0)), [msg("z", 30.0)], None) is None


def test_snapshot_copies_what_render_needs_and_nothing_heavy(src_wd, tmp_path):
    dest, warning = snapshot(src_wd, tmp_path / "demo")
    assert warning is None
    for name in ("moments.json", "chat.json", "chat_raw.json", "transcript.json", "state.json", "info.json",
                 "layouts/1.json", "recipes/1.json", "extracts/1.mp4"):
        assert (dest / name).exists(), name
    assert not (dest / "audio_mix.wav").exists() and not (dest / "timeline" / "chunk_01.md").exists()


def test_snapshot_writes_a_showcase_recipe_and_its_extract(src_wd, tmp_path):
    dest, _ = snapshot(src_wd, tmp_path / "demo")
    r = load_json(Recipe, dest / "recipes" / "2.json")
    assert r.popups and r.zooms[0].target == "content"
    assert (dest / "extracts" / "2.mp4").exists()
    assert not src_wd.recipe(2).exists()  # the source cache is untouched


def test_snapshot_demo_json_has_relative_existing_paths(src_wd, tmp_path):
    dest, _ = snapshot(src_wd, tmp_path / "demo")
    data = json.loads((dest / "demo.json").read_text(encoding="utf-8"))
    assert [m["id"] for m in data["moments"]] == [1, 2] and data["clips"] == []
    for m in data["moments"]:
        assert not Path(m["preview"]).is_absolute() and (dest / m["preview"]).exists()
    assert not (tmp_path / "clips").exists()  # config.CLIPS_ROOT, monkeypatched


def test_snapshot_refuses_a_destination_inside_the_work_root(src_wd):
    with pytest.raises(DemoError):
        snapshot(src_wd, config.WORK_ROOT / "demo")
    with pytest.raises(DemoError):
        snapshot(src_wd, src_wd.dir)
    assert src_wd.moments.exists()


def test_snapshot_without_chat_warns_and_still_works(src_wd, tmp_path):
    src_wd.chat.write_text("[]")
    dest, warning = snapshot(src_wd, tmp_path / "demo")
    assert warning and "showcase" in warning
    assert (dest / "demo.json").exists() and not (dest / "recipes" / "2.json").exists()


def test_cli_demo_snapshot(src_wd, tmp_path, capsys):
    assert main(["demo-snapshot", str(src_wd.vod), "--dest", str(tmp_path / "demo")], work_root=config.WORK_ROOT) == 0
    assert "Demo snapshot" in capsys.readouterr().out


@pytest.mark.slow
def test_demo_render_writes_into_the_snapshot_only(src_wd, tmp_path):
    dest, _ = snapshot(src_wd, tmp_path / "demo")
    out = render_demo(dest, [1, 2])
    assert [p.parent for p in out] == [dest / "out", dest / "out"] and all(p.exists() for p in out)
    data = json.loads((dest / "demo.json").read_text(encoding="utf-8"))
    assert data["clips"] == [p.relative_to(dest).as_posix() for p in out]
    assert [m["id"] for m in data["moments"]] == [1, 2]
    assert not (tmp_path / "clips").exists()


def test_demo_render_refuses_a_recipe_past_the_extract(src_wd, tmp_path, monkeypatch):
    dest, _ = snapshot(src_wd, tmp_path / "demo")
    r = json.loads((dest / "recipes" / "1.json").read_text(encoding="utf-8"))
    r["spans"] = [{"start": 1.0, "end": 19.0}]
    (dest / "recipes" / "1.json").write_text(json.dumps(r))
    monkeypatch.setattr("factory.demo.render_clip", lambda *a: pytest.fail("must not render"))
    with pytest.raises(DemoError, match="extract"):
        render_demo(dest, [1])


def test_cli_demo_render_prints_the_render_contract_line(tmp_path, capsys, monkeypatch):
    from factory import demo
    monkeypatch.setattr(demo, "render_demo", lambda d, ids, prefs_file=None: [Path("C:/clips/03_a b.mp4")])
    assert main(["demo-render", "--dir", str(tmp_path)]) == 0
    assert capsys.readouterr().out.splitlines() == [f"clip 3: {Path('C:/clips/03_a b.mp4')}"]


def test_cli_demo_render_without_snapshot(tmp_path, capsys):
    assert main(["demo-render", "--dir", str(tmp_path / "nothing")]) == 2
    assert "demo-snapshot" in capsys.readouterr().err


def test_showcase_popups_stay_on_screen_until_the_clip_ends():
    r = showcase_recipe(Moment(**moment_dict(2, 10.0, 18.0)), [msg("late", 17.5)], None)
    assert [(p.at, p.at + p.duration) for p in r.popups] == [(14.0, 18.0)]


def test_snapshot_refuses_a_non_snapshot_folder_and_the_clips_or_vod_folder(src_wd, tmp_path):
    other = tmp_path / "precious"
    other.mkdir()
    (other / "keep.txt").write_text("x")
    with pytest.raises(DemoError):
        snapshot(src_wd, other)
    assert (other / "keep.txt").exists()
    config.CLIPS_ROOT.mkdir(parents=True)
    with pytest.raises(DemoError):
        snapshot(src_wd, config.CLIPS_ROOT / "demo")
    with pytest.raises(DemoError):
        snapshot(src_wd, src_wd.vod.parent)
    assert src_wd.vod.exists()


def test_snapshot_replaces_a_previous_snapshot(src_wd, tmp_path):
    dest, _ = snapshot(src_wd, tmp_path / "demo")
    (dest / "stale.txt").write_text("old")
    snapshot(src_wd, dest)
    assert not (dest / "stale.txt").exists() and (dest / "demo.json").exists()


def test_snapshot_of_a_cache_without_moments_keeps_the_old_snapshot(src_wd, tmp_path):
    dest, _ = snapshot(src_wd, tmp_path / "demo")
    src_wd.moments.unlink()
    with pytest.raises(DemoError, match="moments"):
        snapshot(src_wd, dest)
    assert (dest / "demo.json").exists()


def test_snapshot_showcase_skips_a_moment_without_layout(src_wd, tmp_path):
    src_wd.layout(2).unlink()
    dest, warning = snapshot(src_wd, tmp_path / "demo")
    assert warning and "layout" in warning
    assert not (dest / "recipes" / "2.json").exists()


@pytest.mark.parametrize("ids, words", [([2], "has no recipe"), ([9], "not in moments.json")])
def test_demo_render_names_the_moments_with_a_recipe(ids, words, src_wd, tmp_path, monkeypatch):
    src_wd.chat.write_text("[]")  # no showcase: only moment 1 has a recipe
    dest, _ = snapshot(src_wd, tmp_path / "demo")
    (dest / "recipes" / "9.json").write_text((dest / "recipes" / "1.json").read_text())
    monkeypatch.setattr("factory.demo.render_clip", lambda *a: pytest.fail("must not render"))
    with pytest.raises(DemoError, match=rf"clip {ids[0]}: {words} \(moments with a recipe: 1\)"):
        render_demo(dest, ids)


def test_snapshot_held_open_keeps_the_old_snapshot_whole(src_wd, tmp_path, monkeypatch):
    dest, _ = snapshot(src_wd, tmp_path / "demo")
    files = sorted(p for p in dest.rglob("*"))

    def locked(self, target):
        raise PermissionError(13, "file in use")

    monkeypatch.setattr(Path, "rename", locked)
    with pytest.raises(DemoError, match="close the demo app"):
        snapshot(src_wd, dest)
    assert sorted(p for p in dest.rglob("*")) == files
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".demo-old-")]


def test_demo_paths_are_converted_like_the_vod(monkeypatch):
    from factory.cli import build_parser

    monkeypatch.setattr(config, "IS_WINDOWS", False)
    monkeypatch.setattr(config, "IS_WSL", True)
    args = build_parser().parse_args(["demo-snapshot", "v.mp4", "--dest", r"C:\demo"])
    assert args.dest == Path("/mnt/c/demo")
    assert build_parser().parse_args(["demo-render", "--dir", "D:/demo"]).dir == Path("/mnt/d/demo")


def test_demo_render_uses_the_prefs_file(src_wd, tmp_path, monkeypatch):
    from factory.prefs import load_prefs
    dest, _ = snapshot(src_wd, tmp_path / "demo")
    f = tmp_path / "p.json"
    f.write_text(json.dumps({"subtitles": {"font": "bebas"}, "layout": {"cam_side": "bottom"}}))
    seen = []

    def fake_render(wd, i):
        seen.append(wd.prefs())
        return dest / "out" / f"{i:02d}_x.mp4"

    monkeypatch.setattr("factory.demo.render_clip", fake_render)
    render_demo(dest, [1], prefs_file=f)
    assert seen == [load_prefs(f)] and seen[0].subtitles.font == "bebas"


def test_cli_demo_render_passes_the_prefs_file(tmp_path, monkeypatch):
    from factory import demo
    got = {}
    monkeypatch.setattr(demo, "render_demo", lambda d, ids, prefs_file=None: got.update(p=prefs_file) or [])
    assert main(["demo-render", "--dir", str(tmp_path), "--prefs", str(tmp_path / "p.json")]) == 0
    assert got["p"] == tmp_path / "p.json"


def test_demo_render_prefs_apply_the_look_only_and_are_not_kept(src_wd, tmp_path, monkeypatch):
    # The demo recipes always have a hook, pop-ups and zooms: editing rules from the file would fail them.
    from factory.prefs import EditingPrefs, Preferences
    dest, _ = snapshot(src_wd, tmp_path / "demo")
    f = tmp_path / "p.json"
    f.write_text(json.dumps({"subtitles": {"font": "bebas"},
                             "editing": {"hook": False, "popups": False, "zooms": False, "zoom_strength": "tight"}}))
    seen = []
    monkeypatch.setattr("factory.demo.render_clip", lambda wd, i: seen.append(wd.prefs()) or dest / "out" / "x.mp4")
    render_demo(dest, [1], prefs_file=f)
    assert seen[0].subtitles.font == "bebas"
    assert seen[0].editing == EditingPrefs(zoom_strength="tight")
    assert not (dest / "preferences.json").exists()
    render_demo(dest, [1])
    assert seen[1] == Preferences()
