import json
from typing import get_args

import pytest

from factory import config, page
from factory.cli import main
from factory.media import FfmpegError
from factory.page import TYPE_EN, TYPE_FR, build
from factory.paths import WorkDir
from factory.schemas import MomentType


def moment(i, start, end, summary):
    return dict(id=i, start=start, end=end, type="joke_pause", summary=summary, hook=f"hook {i}",
                excerpt=f"extrait {i}", reason="r", speakers=[])


def layout(i, confidence):
    return {"moment_id": i, "scene": "content_only", "content": {"x": 0, "y": 0, "w": 1920, "h": 1080},
            "confidence": confidence}


@pytest.fixture
def wd(mono_track_vod, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CLIPS_ROOT", tmp_path / "clips")
    return WorkDir(mono_track_vod, root=tmp_path / "work")


def write(wd, moments, layouts):
    wd.moments.write_text(json.dumps({"vod": str(wd.vod), "moments": moments}))
    for lay in layouts:
        (wd.layouts_dir / f"{lay['moment_id']}.json").write_text(json.dumps(lay))


def test_page_lists_moments(wd):
    write(wd, [moment(1, 1, 5, "La blague du canard"), moment(2, 8, 14, "Gros fou rire")],
          [layout(1, 0.9), layout(2, 0.9)])
    html = build(wd).read_text(encoding="utf-8")
    assert "La blague du canard" in html and "Gros fou rire" in html
    assert html.count("<video") == 2
    assert (wd.output_dir / "_validation" / "previews" / "1.mp4").exists()
    assert (wd.output_dir / "_validation" / "stills" / "2.png").exists()
    assert "00:00:08" in html and "http" not in html.split("<body")[1]  # self-contained
    assert "“hook 1”" in html  # English quotes by default


def test_page_zero_moments(wd):
    write(wd, [], [])
    assert "No moment" in build(wd).read_text(encoding="utf-8")


def test_page_flags_low_confidence_layout(wd):
    write(wd, [moment(1, 1, 5, "a"), moment(2, 8, 14, "b")], [layout(1, 0.9), layout(2, 0.2)])
    html = build(wd).read_text(encoding="utf-8")
    assert html.count("Check the layout") == 1
    assert html.index("Check the layout") > html.index('id="m2"')


def test_cli_page_rejects_invalid_moments(wd, capsys):
    write(wd, [moment(1, 0, 200, "trop long")], [])
    assert main(["page", str(wd.vod), "--no-open"], work_root=wd.dir.parent) == 2
    assert "180" in capsys.readouterr().err


def test_cli_check_recipe(wd, capsys):
    write(wd, [moment(1, 1, 5, "a")], [layout(1, 0.9)])
    (wd.recipes_dir / "1.json").write_text(json.dumps({"moment_id": 1, "spans": [{"start": 0, "end": 100}],
                                                       "hook": "h", "post_title": "t", "post_description": "d"}))
    assert main(["check", "recipe", str(wd.vod), "1"], work_root=wd.dir.parent) == 2
    assert "90" in capsys.readouterr().err
    assert main(["check", "moments", str(wd.vod)], work_root=wd.dir.parent) == 0


def test_page_shows_twitch_time_when_offset_known(wd):
    write(wd, [moment(1, 8, 14, "a")], [layout(1, 0.9)])
    wd.mark_done("chat", enabled=True, offset=2333.6, messages=10)
    html = build(wd).read_text(encoding="utf-8")
    assert "file 00:00:08" in html and "live 00:39:01" in html


def test_page_single_time_without_offset(wd):
    write(wd, [moment(1, 8, 14, "a")], [layout(1, 0.9)])
    html = build(wd).read_text(encoding="utf-8")
    assert "00:00:08" in html and "live" not in html.split("<main>")[1]


def test_second_build_skips_unchanged_previews(wd, monkeypatch):
    from factory import page

    calls = []
    stills = []

    def fake_preview(vod, start, end, out):
        calls.append((start, end))
        out.write_bytes(b"x")

    def fake_still(vod, lay, t, out, layout_prefs=None):
        stills.append(out.name)
        out.write_bytes(b"x")

    monkeypatch.setattr(page, "_preview", fake_preview)
    monkeypatch.setattr(page, "still", fake_still)
    write(wd, [moment(1, 1, 5, "a"), moment(2, 8, 14, "b")], [layout(1, 0.9), layout(2, 0.9)])
    build(wd)
    assert len(calls) == 2 and len(stills) == 2
    build(wd)
    assert len(calls) == 2 and len(stills) == 2  # nothing re-encoded
    write(wd, [moment(1, 1, 6, "a"), moment(2, 8, 14, "b")], [layout(1, 0.9), layout(2, 0.5)])
    build(wd)
    assert calls[2:] == [(1, 6)]  # only the changed window
    assert sorted(stills[2:]) == [".1.tmp.png", ".2.tmp.png"]  # window change and layout change


def test_every_moment_type_has_a_label_in_both_languages():
    assert set(TYPE_FR) == set(TYPE_EN) == set(get_args(MomentType))


@pytest.fixture
def stub_assets(monkeypatch):
    """No ffmpeg: previews and stills are tiny files; native_path is the identity."""
    from factory import page

    monkeypatch.setattr(page, "_preview", lambda vod, s, e, out: out.write_bytes(b"mp4"))
    monkeypatch.setattr(page, "still", lambda vod, lay, t, out, layout_prefs=None: out.write_bytes(b"png"))
    monkeypatch.setattr(page, "native_path", str)


def test_build_assets_lists_each_moment(wd, stub_assets):
    from pathlib import Path

    from factory.page import build_assets

    write(wd, [moment(1, 1, 5, "a"), moment(2, 8, 14, "b"), moment(3, 15, 20, "c")],
          [layout(1, 0.9), layout(2, 0.2)])
    data = build_assets(wd)
    assert data["vod"] == str(wd.vod) and data["offset"] is None
    ms = data["moments"]
    assert [m["id"] for m in ms] == [1, 2, 3]
    assert [m["low_confidence"] for m in ms] == [False, True, True]
    assert ms[0]["type_label"] == TYPE_EN["joke_pause"] and ms[0]["when"] == "00:00:01"
    assert ms[0]["hook"] == "hook 1" and ms[0]["excerpt"] == "extrait 1" and ms[0]["end"] == 5
    assert all(Path(m["preview"]).exists() for m in ms)
    assert Path(ms[0]["still"]).exists() and Path(ms[1]["still"]).exists()
    assert ms[2]["still"] is None and ms[2]["debug"] is None
    assert ms[0]["debug"] is None  # no debug image written for it


def test_build_assets_reports_debug_image(wd, stub_assets):
    from pathlib import Path

    from factory.page import build_assets

    write(wd, [moment(1, 1, 5, "a")], [layout(1, 0.9)])
    wd.layout_debug(1).write_bytes(b"dbg")
    assert Path(build_assets(wd)["moments"][0]["debug"]).name == "1_debug.png"


def test_build_assets_reports_offset_when_shifted(wd, stub_assets, monkeypatch):
    from factory import page

    write(wd, [moment(1, 100, 105, "a")], [layout(1, 0.9)])
    monkeypatch.setattr(page, "_twitch_offset", lambda wd: 3600.0)
    data = page.build_assets(wd)
    assert data["offset"] == 3600.0
    assert data["moments"][0]["when"] == "file 00:01:40 · live 01:01:40"


def test_moments_command_prints_json_only(wd, stub_assets, capsys):
    write(wd, [moment(1, 1, 5, "La blague é")], [layout(1, 0.9)])
    assert main(["moments", str(wd.vod)], work_root=wd.dir.parent) == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["moments"][0]["summary"] == "La blague é" and "\\u" not in out


def test_moments_command_reports_progress_on_stderr(wd, stub_assets, capsys):
    write(wd, [moment(1, 1, 5, "a"), moment(2, 8, 14, "b")], [layout(1, 0.9), layout(2, 0.9)])
    assert main(["moments", str(wd.vod)], work_root=wd.dir.parent) == 0
    cap = capsys.readouterr()
    assert json.loads(cap.out)["moments"][1]["id"] == 2
    assert cap.err.splitlines() == ["Previewing moment 1/2…", "Previewing moment 2/2…"]


def test_moments_command_without_moments_json_fails_with_a_sentence(wd, capsys):
    assert main(["moments", str(wd.vod)], work_root=wd.dir.parent) == 2
    cap = capsys.readouterr()
    assert cap.out == "" and cap.err.strip()


def test_stills_follow_the_current_layout_prefs(wd, monkeypatch, tmp_path):
    from factory import config, page
    from factory.prefs import LayoutPrefs
    seen = []

    def fake_still(vod, lay, t, out, layout_prefs=LayoutPrefs()):
        seen.append(layout_prefs)
        out.write_bytes(b"x")

    monkeypatch.setattr(page, "_preview", lambda vod, start, end, out: out.write_bytes(b"x"))
    monkeypatch.setattr(page, "still", fake_still)
    prefs_file = tmp_path / "prefs.json"
    prefs_file.write_text(json.dumps({"layout": {"cam_side": "bottom"}}))
    monkeypatch.setattr(config, "PREFS_FILE", prefs_file)
    write(wd, [moment(1, 1, 5, "a")], [layout(1, 0.9)])
    build(wd)
    assert seen == [LayoutPrefs(cam_side="bottom")]
    build(wd)
    assert len(seen) == 1  # unchanged
    prefs_file.write_text(json.dumps({"layout": {"cam_side": "top"}}))
    build(wd)
    assert seen[1:] == [LayoutPrefs()]  # a preference change redoes the still


def run_trim(wd, tmp_path, *args):
    return main(["trim-moment", str(wd.vod), *args], work_root=tmp_path / "work")


def test_trim_moment_moves_the_edge_and_makes_the_media_again(wd, tmp_path, capsys):
    write(wd, [moment(1, 1, 5, "a"), moment(2, 8, 14, "b")], [layout(1, 0.9), layout(2, 0.9)])
    build(wd)
    root = wd.output_dir / "_validation"
    kept = (root / "previews" / "2.mp4").stat().st_mtime_ns
    layout_before = wd.layout(1).read_bytes()
    capsys.readouterr()
    assert run_trim(wd, tmp_path, "1", "--end", "0.5") == 0
    shown = json.loads(capsys.readouterr().out)
    assert (shown["id"], shown["start"], shown["end"]) == (1, 1, 5.5)
    assert shown["preview"] and shown["still"]
    saved = {m["id"]: m for m in json.loads(wd.moments.read_text())["moments"]}
    assert (saved[1]["start"], saved[1]["end"]) == (1, 5.5) and (saved[2]["start"], saved[2]["end"]) == (8, 14)
    assert (root / "previews" / "2.mp4").stat().st_mtime_ns == kept  # the other moments are not made again
    assert wd.layout(1).read_bytes() == layout_before  # the layout stays, as when a clip is trimmed


def test_trim_moment_refused_writes_nothing(wd, tmp_path, capsys):
    write(wd, [moment(1, 1, 5, "a")], [layout(1, 0.9)])
    before = wd.moments.read_bytes()
    assert run_trim(wd, tmp_path, "1", "--start", "3.8") == 2
    assert "start cannot go that close" in capsys.readouterr().err
    assert run_trim(wd, tmp_path, "9", "--end", "1") == 2
    assert wd.moments.read_bytes() == before


def test_trim_moment_follows_the_speakers(wd, tmp_path):
    spk = [{"start": 1, "end": 5, "speaker": "streamer"}]
    write(wd, [{**moment(1, 1, 5, "a"), "speakers": spk}], [layout(1, 0.9)])
    assert run_trim(wd, tmp_path, "1", "--end", "-1") == 0
    assert run_trim(wd, tmp_path, "1", "--end", "1.5") == 0
    assert json.loads(wd.moments.read_text())["moments"][0]["speakers"] == [{"start": 1, "end": 5.5, "speaker": "streamer"}]


def test_trim_moment_both_edges_makes_the_media_once(wd, tmp_path, monkeypatch, capsys):
    write(wd, [moment(1, 1, 5, "a")], [layout(1, 0.9)])
    made = []
    monkeypatch.setattr(page, "_preview", lambda vod, s, e, out: (made.append((s, e)), out.write_bytes(b"x")))
    monkeypatch.setattr(page, "still", lambda vod, lay, t, out, layout_prefs=None: out.write_bytes(b"x"))
    assert run_trim(wd, tmp_path, "1", "--start", "-0.5", "--end", "0.5") == 0
    assert made == [(0.5, 5.5)]


def test_trim_moment_only_makes_that_moments_media(wd, tmp_path, monkeypatch, capsys):
    write(wd, [moment(1, 1, 5, "a"), moment(2, 8, 14, "b")], [layout(1, 0.9), layout(2, 0.9)])
    made = []
    monkeypatch.setattr(page, "_preview", lambda vod, s, e, out: (made.append(out.name), out.write_bytes(b"x")))
    monkeypatch.setattr(page, "still", lambda vod, lay, t, out, layout_prefs=None: out.write_bytes(b"x"))
    assert run_trim(wd, tmp_path, "1", "--end", "0.5") == 0
    assert made and all(name.endswith("1.tmp.mp4") for name in made)


def test_trim_moment_moves_the_layout_stamp(wd, tmp_path, capsys):
    write(wd, [moment(1, 1, 5, "a")], [layout(1, 0.9)])
    wd.layout_src(1).write_text(json.dumps({"start": 1, "end": 5}))
    assert run_trim(wd, tmp_path, "1", "--end", "0.5") == 0
    assert json.loads(wd.layout_src(1).read_text()) == {"start": 1, "end": 5.5}


@pytest.mark.parametrize("error", [FfmpegError("ffmpeg", "boom"), OSError("disk full")])
def test_trim_moment_failed_media_puts_the_files_back(wd, tmp_path, monkeypatch, capsys, error):
    write(wd, [moment(1, 1, 5, "a")], [layout(1, 0.9)])
    wd.layout_src(1).write_text(json.dumps({"start": 1, "end": 5}))
    build(wd)
    preview = wd.output_dir / "_validation" / "previews" / "1.mp4"
    before = wd.moments.read_bytes(), wd.layout_src(1).read_bytes(), preview.read_bytes()

    def fail(vod, s, e, out):
        out.write_bytes(b"partial")
        raise error

    monkeypatch.setattr(page, "_preview", fail)
    capsys.readouterr()
    assert run_trim(wd, tmp_path, "1", "--end", "0.5") != 0
    assert str(error) in capsys.readouterr().err
    assert (wd.moments.read_bytes(), wd.layout_src(1).read_bytes(), preview.read_bytes()) == before  # still the old window
    assert not list(preview.parent.glob(".*"))  # no partial left behind


def test_trim_moment_refused_past_the_longest_moment_in_french(wd, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FACTORY_LANG", "fr")
    write(wd, [moment(1, 1, 5, "a")], [layout(1, 0.9)])
    monkeypatch.setattr("factory.edits.MAX_MOMENT_SECONDS", 4.2)
    assert run_trim(wd, tmp_path, "1", "--end", "0.5") == 2
    assert "trop long" in capsys.readouterr().err


def test_trim_moment_past_the_range_covers_first(wd, tmp_path, capsys, monkeypatch):
    from factory import transcribe
    write(wd, [moment(1, 4, 8, "a")], [layout(1, 0.9)])
    wd.info.write_text(json.dumps({"duration": 20.0, "width": 1920, "height": 1080, "fps": 30.0, "audio_streams": 1}))
    wd.transcript.write_text(json.dumps({"segments": []}))
    wd.mark_done("transcribe", language="fr", intervals=[[3.5, 20.0]])
    calls = []
    monkeypatch.setattr(transcribe, "transcribe_window", lambda wav, a, b, lang, model="large-v3": calls.append((a, b)) or [])
    assert run_trim(wd, tmp_path, "1", "--start", "-1") == 0
    assert calls == [(0.0, 6.5)]


def test_cover_failure_leaves_moment_unchanged(wd, tmp_path, capsys, monkeypatch):
    from factory import transcribe
    write(wd, [moment(1, 4, 8, "a")], [layout(1, 0.9)])
    wd.info.write_text(json.dumps({"duration": 20.0, "width": 1920, "height": 1080, "fps": 30.0, "audio_streams": 1}))
    wd.transcript.write_text(json.dumps({"segments": []}))
    wd.mark_done("transcribe", language="fr", intervals=[[3.5, 20.0]])

    def boom(*a, **k):
        raise RuntimeError("whisper died")

    monkeypatch.setattr(transcribe, "transcribe_window", boom)
    before = wd.moments.read_bytes()
    assert run_trim(wd, tmp_path, "1", "--start", "-1") == 2
    assert wd.moments.read_bytes() == before and "whisper died" in capsys.readouterr().err
