import json

import pytest

from conftest import recipe_dict
from factory import config
from factory.cli import main
from factory.output import load_rendered, publish, save_rendered
from factory.paths import WorkDir
from factory.schemas import Recipe


@pytest.fixture
def wd(mono_track_vod, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CLIPS_ROOT", tmp_path / "clips")
    return WorkDir(mono_track_vod, root=tmp_path / "work")


def _pub(wd, tmp_path, i, title, data=b"x", end=9.0):
    r = Recipe.model_validate(recipe_dict(moment_id=i, spans=[{"start": 1.0, "end": end}], post_title=title,
                                          post_description=f"Desc {title}"))
    wd.recipe(i).parent.mkdir(parents=True, exist_ok=True)
    wd.recipe(i).write_text(r.model_dump_json(), encoding="utf-8")
    video = tmp_path / "clip.mp4"
    video.write_bytes(data)
    return publish(wd, i, video, r)


def _run(wd, tmp_path, *args):
    return main([*args[:1], str(wd.vod), *args[1:]], work_root=tmp_path / "work")


def test_clips_lists_rendered_with_titles(wd, tmp_path, capsys):
    _pub(wd, tmp_path, 2, "Deux", end=6.0)
    _pub(wd, tmp_path, 1, "Un", end=9.0)
    assert _run(wd, tmp_path, "clips") == 0
    out = json.loads(capsys.readouterr().out)
    assert out["moments"] == 0
    assert [c["id"] for c in out["clips"]] == [1, 2]
    assert [c["duration"] for c in out["clips"]] == [8.0, 5.0]
    assert out["clips"][0]["title"] == "Un" and out["clips"][0]["description"] == "Desc Un"
    assert out["clips"][0]["file"].endswith("01_un.mp4")
    assert out["clips"][0]["hook"] == "h"  # the app's Text tab edits the rendered hook


def test_clips_without_moments_is_empty(wd, tmp_path, capsys):
    assert _run(wd, tmp_path, "clips") == 0
    assert json.loads(capsys.readouterr().out) == {"moments": 0, "clips": []}


def test_retire_except_keeps_listed(wd, tmp_path, capsys):
    for i in (1, 2, 3):
        _pub(wd, tmp_path, i, f"c{i}")
    assert _run(wd, tmp_path, "retire", "--except", "2") == 0
    lines = capsys.readouterr().out.splitlines()
    assert [l.split(":")[0] for l in lines] == ["retired 1", "retired 3"]
    assert list(load_rendered(wd).clips) == [2]
    assert sorted(p.name for p in wd.output_dir.glob("*.mp4")) == ["02_c2.mp4"]


def test_retitle_renames_and_versions(wd, tmp_path, capsys):
    _pub(wd, tmp_path, 1, "A", data=b"old")
    r = Recipe.model_validate(recipe_dict(moment_id=1, spans=[{"start": 1.0, "end": 9.0}], post_title="B",
                                          post_description="New"))
    wd.recipe(1).write_text(r.model_dump_json(), encoding="utf-8")
    assert _run(wd, tmp_path, "retitle", "1") == 0
    assert capsys.readouterr().out.strip() == f"clip 1: {wd.output_dir / '01_b.mp4'}"
    assert (wd.output_dir / "01_b.mp4").read_bytes() == b"old"
    assert (wd.output_dir / "previous" / "01_a.v1.mp4").read_bytes() == b"old"
    assert not (wd.output_dir / "01_a.mp4").exists()
    assert load_rendered(wd).clips[1].recipe["post_title"] == "B"


def test_retitle_unknown_id_exits_2(wd, tmp_path):
    assert _run(wd, tmp_path, "retitle", "7") == 2


def test_clips_survives_invalid_recipe_and_moments(wd, tmp_path, capsys):
    # A cancelled round can leave a recipe the editor wrote half-way: reopening must still list the clips.
    _pub(wd, tmp_path, 1, "Un", end=9.0)
    _pub(wd, tmp_path, 2, "Deux", end=6.0)
    wd.recipe(1).write_text('{"moment_id": 1, "spans": "oops"}', encoding="utf-8")
    wd.moments.write_text('{"moments": [{"id": 1}, {"id": 2}]}', encoding="utf-8")
    assert _run(wd, tmp_path, "clips") == 0
    out = json.loads(capsys.readouterr().out)
    assert out["moments"] == 2
    # Card 1 comes from the snapshot of what was rendered, not from the broken recipe.
    assert [(c["id"], c["title"], c["duration"]) for c in out["clips"]] == [(1, "Un", 8.0), (2, "Deux", 5.0)]


def test_clips_without_snapshot_and_invalid_recipe_gives_empty_card(wd, tmp_path, capsys):
    _pub(wd, tmp_path, 1, "Un")
    rec = load_rendered(wd)
    rec.clips[1] = rec.clips[1].model_copy(update={"recipe": None})
    save_rendered(wd, rec)
    wd.recipe(1).write_text("not json", encoding="utf-8")
    wd.moments.write_text("not json", encoding="utf-8")
    assert _run(wd, tmp_path, "clips") == 0
    out = json.loads(capsys.readouterr().out)
    assert out["moments"] == 0
    assert out["clips"][0]["title"] == "" and out["clips"][0]["duration"] == 0.0
    assert out["clips"][0]["hook"] == ""


def test_retitle_snapshot_keeps_the_rendered_video_fields(wd, tmp_path, capsys):
    # Only the title and description are applied: a span change made alongside still shows in diff and needs a render.
    _pub(wd, tmp_path, 1, "A", data=b"old")
    r = Recipe.model_validate(recipe_dict(moment_id=1, spans=[{"start": 2.0, "end": 9.0}], post_title="B",
                                          post_description="New"))
    wd.recipe(1).write_text(r.model_dump_json(), encoding="utf-8")
    assert _run(wd, tmp_path, "retitle", "1") == 0
    snap = load_rendered(wd).clips[1].recipe
    assert snap["post_title"] == "B" and snap["post_description"] == "New"
    assert snap["spans"][0]["start"] == 1.0
    capsys.readouterr()
    assert _run(wd, tmp_path, "diff", "1") == 0
    assert "start: 1.00 -> 2.00" in capsys.readouterr().out


def test_clips_lists_undo_count(wd, tmp_path, capsys):
    from factory import history
    _pub(wd, tmp_path, 1, "Un")
    _pub(wd, tmp_path, 2, "Deux")
    history.snapshot(wd, 1, "agent")
    assert _run(wd, tmp_path, "clips") == 0
    assert [(c["id"], c["undo"]) for c in json.loads(capsys.readouterr().out)["clips"]] == [(1, 1), (2, 0)]
