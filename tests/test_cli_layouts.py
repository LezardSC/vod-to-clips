import json

from conftest import moment_dict
from factory.cli import main
from factory.paths import WorkDir


def write_moments(wd: WorkDir, moments: list[dict]) -> None:
    wd.moments.write_text(json.dumps({"vod": str(wd.vod), "moments": moments}))


def test_layouts_writes_one_file_per_moment(mono_track_vod, tmp_path, capsys):
    wd = WorkDir(mono_track_vod, root=tmp_path)
    write_moments(wd, [moment_dict(1, 1, 5), moment_dict(2, 10, 15)])
    assert main(["layouts", str(mono_track_vod)], work_root=tmp_path) == 0
    out = capsys.readouterr().out
    assert "(confidence " in out and "confiance" not in out
    for i in (1, 2):
        lay = json.loads((wd.layouts_dir / f"{i}.json").read_text(encoding="utf-8"))
        assert lay["moment_id"] == i and lay["scene"] == "content_only"  # test pattern has no face
        assert (wd.layouts_dir / f"{i}_debug.png").exists()


def test_layouts_keeps_existing_unless_forced(mono_track_vod, tmp_path):
    wd = WorkDir(mono_track_vod, root=tmp_path)
    write_moments(wd, [moment_dict(1, 1, 5)])
    custom = {"moment_id": 1, "scene": "content_only", "content": {"x": 0, "y": 0, "w": 10, "h": 10},
              "confidence": 0.9}
    (wd.layouts_dir / "1.json").write_text(json.dumps(custom))
    assert main(["layouts", str(mono_track_vod)], work_root=tmp_path) == 0
    assert json.loads((wd.layouts_dir / "1.json").read_text(encoding="utf-8"))["confidence"] == 0.9
    assert main(["layouts", str(mono_track_vod), "--force", "layouts"], work_root=tmp_path) == 0
    assert json.loads((wd.layouts_dir / "1.json").read_text(encoding="utf-8"))["confidence"] == 0.0


def test_layouts_rejects_invalid_moments(mono_track_vod, tmp_path, capsys):
    wd = WorkDir(mono_track_vod, root=tmp_path)
    write_moments(wd, [moment_dict(1, 0, 200)])
    assert main(["layouts", str(mono_track_vod)], work_root=tmp_path) == 2
    assert "180" in capsys.readouterr().err


def test_moment_past_vod_end_rejected(mono_track_vod, tmp_path, capsys):
    wd = WorkDir(mono_track_vod, root=tmp_path)
    write_moments(wd, [moment_dict(1, 100, 150)])
    assert main(["check", "moments", str(mono_track_vod)], work_root=tmp_path) == 2
    assert main(["layouts", str(mono_track_vod)], work_root=tmp_path) == 2
    assert "VOD" in capsys.readouterr().err


def test_check_says_ok_when_valid(mono_track_vod, tmp_path, capsys):
    # Silence on success left Claude unsure the check had run.
    wd = WorkDir(mono_track_vod, root=tmp_path)
    write_moments(wd, [moment_dict(1, 1, 5), moment_dict(2, 6, 9)])
    assert main(["check", "moments", str(mono_track_vod)], work_root=tmp_path) == 0
    assert "OK: 2 moments" in capsys.readouterr().out
    (wd.recipes_dir / "1.json").write_text(json.dumps({"moment_id": 1, "spans": [{"start": 1, "end": 5}],
                                                      "hook": "h", "post_title": "t", "post_description": "d"}))
    assert main(["check", "recipe", str(mono_track_vod), "1"], work_root=tmp_path) == 0
    assert "OK" in capsys.readouterr().out


def test_recipe_span_past_vod_end_rejected(mono_track_vod, tmp_path, capsys):
    wd = WorkDir(mono_track_vod, root=tmp_path)
    write_moments(wd, [moment_dict(1, 1, 9)])
    (wd.recipes_dir / "1.json").write_text(json.dumps({"moment_id": 1, "spans": [
        {"start": 1, "end": 9}, {"start": 15, "end": 40}], "hook": "h", "post_title": "t", "post_description": "d"}))
    assert main(["check", "recipe", str(mono_track_vod), "1"], work_root=tmp_path) == 2
    assert "VOD" in capsys.readouterr().err


def test_layout_recomputed_when_moment_window_changes(mono_track_vod, tmp_path):
    wd = WorkDir(mono_track_vod, root=tmp_path)
    write_moments(wd, [moment_dict(1, 1, 5)])
    assert main(["layouts", str(mono_track_vod)], work_root=tmp_path) == 0
    lay = json.loads((wd.layouts_dir / "1.json").read_text(encoding="utf-8"))
    lay["confidence"] = 0.9  # pretend the layout-checker edited it
    (wd.layouts_dir / "1.json").write_text(json.dumps(lay))
    assert main(["layouts", str(mono_track_vod)], work_root=tmp_path) == 0
    assert json.loads((wd.layouts_dir / "1.json").read_text(encoding="utf-8"))["confidence"] == 0.9  # same window: kept
    write_moments(wd, [moment_dict(1, 10, 15)])  # a new run reused id 1 for another moment
    assert main(["layouts", str(mono_track_vod)], work_root=tmp_path) == 0
    assert json.loads((wd.layouts_dir / "1.json").read_text(encoding="utf-8"))["confidence"] == 0.0


def test_recipe_zoom_without_camera_rejected(mono_track_vod, tmp_path, capsys):
    wd = WorkDir(mono_track_vod, root=tmp_path)
    write_moments(wd, [moment_dict(1, 1, 9)])
    (wd.layouts_dir / "1.json").write_text(json.dumps({"moment_id": 1, "scene": "content_only",
                                                       "content": {"x": 0, "y": 0, "w": 1920, "h": 1080},
                                                       "confidence": 0.0}))
    recipe = {"moment_id": 1, "spans": [{"start": 1, "end": 9}], "zooms": [{"start": 2, "end": 4}],
              "hook": "h", "post_title": "t", "post_description": "d"}
    (wd.recipes_dir / "1.json").write_text(json.dumps(recipe))
    assert main(["check", "recipe", str(mono_track_vod), "1"], work_root=tmp_path) == 2
    assert "zoom" in capsys.readouterr().err
    (wd.recipes_dir / "1.json").write_text(json.dumps({**recipe, "zooms": []}))
    assert main(["check", "recipe", str(mono_track_vod), "1"], work_root=tmp_path) == 0
