import json

import pytest

from conftest import recipe_dict
from factory import cli, history
from factory.cli import main
from factory.media import probe
from factory.output import load_rendered, publish, save_rendered
from factory.render import RenderError, render_clip
from factory.schemas import Recipe
from test_render import wd, write_recipe  # noqa: F401  (fixture)


def _run(wd, tmp_path, *args):
    n = 2 if args[0] == "history" else 1  # `history <action> <vod>`
    return main([*args[:n], str(wd.vod), *args[n:]], work_root=tmp_path / "work")


def _recipe(wd):
    return json.loads(wd.recipe(1).read_text())


def _publish_current(wd, tmp_path, data=b"old"):
    video = tmp_path / "clip.mp4"
    video.write_bytes(data)
    return publish(wd, 1, video, Recipe.model_validate_json(wd.recipe(1).read_text()))


@pytest.fixture
def published(wd, tmp_path):
    write_recipe(wd)
    _publish_current(wd, tmp_path)
    return wd


@pytest.fixture
def fake_render(monkeypatch, tmp_path):
    def render(wd, moment_id):
        return _publish_current(wd, tmp_path, data=b"new")
    monkeypatch.setattr(cli, "render_clip", render)


TRIM = '{"op":"trim","end":0.5}'


def test_edit_trim_prints_card_with_undo_1(published, tmp_path, capsys, fake_render):
    capsys.readouterr()
    assert _run(published, tmp_path, "edit", "1", TRIM) == 0
    card = json.loads(capsys.readouterr().out)
    assert set(card) == {"id", "file", "title", "description", "hook", "duration", "undo"}
    assert card["id"] == 1 and card["undo"] == 1 and card["duration"] == 8.5
    assert _recipe(published)["spans"][-1]["end"] == 9.5


def test_edit_invalid_json_exit_2_files_unchanged(published, tmp_path, capsys):
    before = published.recipe(1).read_bytes()
    for bad in ("{nope", '{"op":"zoom"}'):
        assert _run(published, tmp_path, "edit", "1", bad) == 2
    assert "invalid edit" in capsys.readouterr().err
    assert published.recipe(1).read_bytes() == before
    assert history.steps(published, 1) == 0


def test_edit_refused_trim_leaves_no_history_entry(published, tmp_path, capsys):
    before = published.recipe(1).read_bytes()
    assert _run(published, tmp_path, "edit", "1", '{"op":"trim","start":99}') == 2
    assert capsys.readouterr().err.strip()
    assert published.recipe(1).read_bytes() == before
    assert history.steps(published, 1) == 0


def test_edit_render_failure_restores_files(published, tmp_path, capsys, monkeypatch):
    def boom(wd, moment_id):
        raise RenderError("render exploded")
    monkeypatch.setattr(cli, "render_clip", boom)
    before = published.recipe(1).read_bytes()
    clip = load_rendered(published).clips[1].mp4
    assert _run(published, tmp_path, "edit", "1", TRIM) == 2
    assert "render exploded" in capsys.readouterr().err
    assert published.recipe(1).read_bytes() == before
    assert history.steps(published, 1) == 0
    assert load_rendered(published).clips[1].mp4 == clip


def test_edit_unexpected_error_restores_files(published, tmp_path, capsys, monkeypatch):
    before = published.recipe(1).read_bytes()

    def half_written(wd, moment_id, edit):  # the recipe is written, then the next write fails (e.g. a locked file)
        wd.recipe(moment_id).write_text(before.decode().replace("9.0", "9.5"))
        raise PermissionError("moments.json is locked")
    monkeypatch.setattr(cli, "apply_edit", half_written)
    assert _run(published, tmp_path, "edit", "1", TRIM) == 2
    assert "moments.json is locked" in capsys.readouterr().err
    assert published.recipe(1).read_bytes() == before
    assert history.steps(published, 1) == 0


def test_edit_failed_rollback_keeps_the_original_message_first(published, tmp_path, capsys, monkeypatch):
    def refuse(wd, moment_id, edit):
        raise RuntimeError("the edit broke")

    def broken_rollback(wd, moment_id):
        raise OSError("the rollback broke")
    monkeypatch.setattr(cli, "apply_edit", refuse)
    monkeypatch.setattr(history, "rollback", broken_rollback)
    assert _run(published, tmp_path, "edit", "1", TRIM) == 2
    err = capsys.readouterr().err
    assert err.startswith("the edit broke") and "the rollback broke" in err


def test_history_undo_render_failure_is_a_clean_exit_2(published, tmp_path, capsys, monkeypatch):
    def boom(wd, moment_id):
        raise RenderError("render exploded")
    monkeypatch.setattr(history, "undo", boom)
    assert _run(published, tmp_path, "history", "undo", "1") == 2
    assert capsys.readouterr().err.strip() == "render exploded"


def test_edit_title_uses_retitle_no_render(published, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "render_clip", lambda *a: pytest.fail("no render for a title"))
    assert _run(published, tmp_path, "edit", "1", '{"op":"text","field":"post_title","text":"Autre titre"}') == 0
    card = json.loads(capsys.readouterr().out)
    assert card["title"] == "Autre titre" and card["undo"] == 1
    assert card["file"].endswith("01_autre-titre.mp4")


def test_edit_noop_adds_no_undo_step(published, tmp_path, capsys):
    assert _run(published, tmp_path, "edit", "1", '{"op":"text","field":"post_title","text":"Le titre test"}') == 0
    assert json.loads(capsys.readouterr().out)["undo"] == 0


def test_history_undo_prints_card(published, tmp_path, capsys, fake_render):
    assert _run(published, tmp_path, "edit", "1", TRIM) == 0
    capsys.readouterr()
    assert _run(published, tmp_path, "history", "undo", "1") == 0
    card = json.loads(capsys.readouterr().out)
    assert card["undo"] == 0 and card["duration"] == 8.0
    assert _recipe(published)["spans"][-1]["end"] == 9.0


def test_history_undo_nothing_exit_2(published, tmp_path, capsys):
    assert _run(published, tmp_path, "history", "undo", "1") == 2
    assert capsys.readouterr().err.strip()


def test_history_snapshot_then_prune(published, tmp_path, capsys):
    assert _run(published, tmp_path, "history", "snapshot") == 0
    assert history.steps(published, 1) == 1
    assert _run(published, tmp_path, "history", "prune") == 0
    assert capsys.readouterr().out == ""  # the round changed nothing
    assert history.steps(published, 1) == 0
    assert _run(published, tmp_path, "history", "snapshot", "--ids", "1") == 0
    _recipe_new = _recipe(published)
    _recipe_new["post_title"] = "Changed"
    published.recipe(1).write_text(json.dumps(_recipe_new))
    assert _run(published, tmp_path, "history", "prune") == 0
    assert capsys.readouterr().out.strip() == "kept: 1"
    assert history.steps(published, 1) == 1


def test_history_finish_prints_kept_versions(published, tmp_path, capsys, fake_render):
    assert _run(published, tmp_path, "edit", "1", TRIM) == 0
    capsys.readouterr()
    assert _run(published, tmp_path, "history", "finish") == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and lines[0].startswith("kept: ") and "previous" in lines[0]
    assert history.steps(published, 1) == 0


def test_history_finish_without_workdir_ok(mono_track_vod, tmp_path, capsys):
    assert main(["history", "finish", str(mono_track_vod)], work_root=tmp_path / "nowork") == 0
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""


@pytest.mark.slow
def test_edit_end_renders_longer_clip(wd, tmp_path, capsys):
    write_recipe(wd)
    first = render_clip(wd, 1)
    before = probe(first).duration
    capsys.readouterr()
    assert _run(wd, tmp_path, "edit", "1", TRIM) == 0
    card = json.loads(capsys.readouterr().out)
    from pathlib import Path
    assert abs(probe(Path(card["file"])).duration - (before + 0.5)) < 0.1


def test_subs_json_loads_a_file_with_a_stale_streamer_mark(published, tmp_path, capsys):
    published.subs(1).write_text(json.dumps({"moment_id": 1, "streamer": [0.5, 2.5]}))  # 0.5 s: no word there
    capsys.readouterr()
    assert _run(published, tmp_path, "subs", "1", "--json") == 0
    cues = json.loads(capsys.readouterr().out)["cues"]
    assert [c["streamer"] for c in cues] == [False, True, False, False]


def test_history_snapshot_goes_on_after_a_clip_that_fails(published, tmp_path, capsys):
    rec = load_rendered(published)
    rec.clips[2] = rec.clips[1]
    rec.clips[3] = rec.clips[1]
    save_rendered(published, rec)
    published.recipe(3).write_text(published.recipe(1).read_text())
    assert _run(published, tmp_path, "history", "snapshot") == 2  # clip 2 has no recipe
    assert "clip 2" in capsys.readouterr().err
    assert (history.steps(published, 1), history.steps(published, 2), history.steps(published, 3)) == (1, 0, 1)


def test_undo_of_a_trim_puts_the_layout_stamp_back(published, tmp_path, capsys, fake_render):
    window = json.loads(published.moments.read_text())["moments"][0]
    stamp = {"start": window["start"], "end": window["end"]}
    published.layout_src(1).write_text(json.dumps(stamp))
    assert _run(published, tmp_path, "edit", "1", TRIM) == 0
    assert json.loads(published.layout_src(1).read_text()) != stamp
    assert _run(published, tmp_path, "history", "undo", "1") == 0
    assert json.loads(published.layout_src(1).read_text()) == stamp
