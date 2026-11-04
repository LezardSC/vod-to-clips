import json
from pathlib import Path

import pytest

from conftest import moment_dict, recipe_dict
from factory import config, history, history_entries, output, render
from factory.history import HistoryError
from factory.output import OutputError, load_rendered, publish
from factory.paths import WorkDir
from factory.schemas import Recipe


@pytest.fixture
def wd(mono_track_vod, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CLIPS_ROOT", tmp_path / "clips")
    w = WorkDir(mono_track_vod, root=tmp_path / "work")
    for i in (1, 2):
        _write_recipe(w, i, _recipe(i))
        w.layout(i).write_text(json.dumps({"layout": i}), encoding="utf-8")
    w.moments.write_text(json.dumps({"vod": "v", "moments": [moment_dict(1, 0.0, 30.0), moment_dict(2, 40.0, 70.0)]}),
                         encoding="utf-8")
    return w


@pytest.fixture
def no_render(monkeypatch):
    def fail(wd, moment_id):
        raise AssertionError("render_clip must not be called")
    monkeypatch.setattr(render, "render_clip", fail)


def _recipe(i=1, title="Le titre test", end=9.0) -> Recipe:
    return Recipe.model_validate(recipe_dict(moment_id=i, spans=[{"start": 1.0, "end": end}], hook="Hook",
                                             post_title=title, post_description="Une description. #test"))


def _write_recipe(wd, i, recipe):
    wd.recipe(i).write_text(recipe.model_dump_json(indent=2), encoding="utf-8")


def _pub(wd, tmp_path, data, i=1):
    """Publish `data` as clip i with the recipe on disk, as render_clip does."""
    video = tmp_path / "clip.mp4"
    video.write_bytes(data)
    return publish(wd, i, video, Recipe.model_validate_json(wd.recipe(i).read_text(encoding="utf-8")))


def _moment(wd, i):
    return next(m for m in json.loads(wd.moments.read_text(encoding="utf-8"))["moments"] if m["id"] == i)


def _current(wd, i=1) -> Path:
    return Path(load_rendered(wd).clips[i].mp4)


def _previous(wd):
    prev = wd.output_dir / "previous"
    return sorted(prev.iterdir()) if prev.exists() else []


def _edit_end(wd, i=1, end=8.0):
    _write_recipe(wd, i, _recipe(i, end=end))
    ml = json.loads(wd.moments.read_text(encoding="utf-8"))
    for m in ml["moments"]:
        if m["id"] == i:
            m["end"] = m["end"] - 1
    wd.moments.write_text(json.dumps(ml), encoding="utf-8")


def test_publish_in_review_moves_replaced_clip_to_history(wd, tmp_path):
    _pub(wd, tmp_path, b"v1")
    assert history.snapshot(wd, 1, "manual") == 1
    _pub(wd, tmp_path, b"v2")
    assert _previous(wd) == []
    assert (wd.history_dir / "1" / "1" / "video.mp4").read_bytes() == b"v1"
    assert _current(wd).read_bytes() == b"v2"


def test_publish_outside_review_unchanged(wd, tmp_path):
    _pub(wd, tmp_path, b"v1")
    _pub(wd, tmp_path, b"v2")
    assert [p.name for p in _previous(wd)] == ["01_le-titre-test.v1.mp4"]
    assert not wd.history_dir.exists()


def test_publish_twice_in_one_open_entry_deletes_the_intermediate_clip(wd, tmp_path):
    _pub(wd, tmp_path, b"v1")
    history.snapshot(wd, 1, "agent")
    _pub(wd, tmp_path, b"v2")
    _pub(wd, tmp_path, b"v3")  # the same round renders the clip again
    assert (wd.history_dir / "1" / "1" / "video.mp4").read_bytes() == b"v1"
    assert _previous(wd) == []
    assert [p.read_bytes() for p in wd.output_dir.glob("*.mp4")] == [b"v3"]


def test_publish_after_close_with_new_snapshot_uses_new_entry(wd, tmp_path):
    _pub(wd, tmp_path, b"v1")
    history.snapshot(wd, 1, "manual")
    _pub(wd, tmp_path, b"v2")
    history.close(wd, 1)
    assert history_entries.replaced_slot(wd, 1) is None
    assert history.snapshot(wd, 1, "manual") == 2
    assert history_entries.replaced_slot(wd, 1) == wd.history_dir / "1" / "2" / "video.mp4"
    _pub(wd, tmp_path, b"v3")
    assert (wd.history_dir / "1" / "2" / "video.mp4").read_bytes() == b"v2"
    assert history.steps(wd, 1) == 2


def test_undo_restores_files_and_video(wd, tmp_path, no_render):
    _pub(wd, tmp_path, b"v1")
    recipe0, moment0 = wd.recipe(1).read_text(encoding="utf-8"), _moment(wd, 1)
    history.snapshot(wd, 1, "manual")
    _edit_end(wd)
    wd.subs(1).write_text(json.dumps({"moment_id": 1, "fixes": [{"at": 2.0, "text": "mot"}]}), encoding="utf-8")
    _pub(wd, tmp_path, b"v2")
    history.close(wd, 1)

    mp4 = history.undo(wd, 1)
    assert wd.recipe(1).read_text(encoding="utf-8") == recipe0
    assert not wd.subs(1).exists()
    assert _moment(wd, 1) == moment0
    assert mp4 == _current(wd) and mp4.read_bytes() == b"v1"
    assert [p.read_bytes() for p in wd.output_dir.glob("*.mp4")] == [b"v1"]
    assert history.steps(wd, 1) == 0
    clip = load_rendered(wd).clips[1]
    assert clip.recipe == _recipe().model_dump() and clip.subs is None
    assert _previous(wd) == []


def test_undo_restores_subs_that_existed(wd, tmp_path, no_render):
    subs0 = json.dumps({"moment_id": 1, "censor": [2.0]})
    wd.subs(1).write_text(subs0, encoding="utf-8")
    _pub(wd, tmp_path, b"v1")
    history.snapshot(wd, 1, "manual")
    wd.subs(1).write_text(json.dumps({"moment_id": 1}), encoding="utf-8")
    _pub(wd, tmp_path, b"v2")
    history.undo(wd, 1)
    assert wd.subs(1).read_text(encoding="utf-8") == subs0
    assert load_rendered(wd).clips[1].subs == json.loads(subs0)


def test_retitle_of_a_clip_without_an_open_entry_keeps_a_version(wd, tmp_path, no_render):
    _pub(wd, tmp_path, b"v1")
    wd.history_dir.mkdir()  # left by a clip whose changes were all undone, or by a snapshot that failed on this clip
    _write_recipe(wd, 1, _recipe(title="Autre titre"))
    output.retitle(wd, 1)
    assert len(_previous(wd)) == 1


def test_undo_title_only_renames_back(wd, tmp_path, no_render):
    old = _pub(wd, tmp_path, b"v1")
    history.snapshot(wd, 1, "manual")
    _write_recipe(wd, 1, _recipe(title="Autre titre"))
    new = output.retitle(wd, 1)
    history.close(wd, 1)
    assert new.name == "01_autre-titre.mp4" and not old.exists()

    assert history.undo(wd, 1) == old
    assert old.read_bytes() == b"v1" and not new.exists()
    assert _previous(wd) == []
    assert load_rendered(wd).clips[1].recipe["post_title"] == "Le titre test"


def test_undo_without_video_renders_and_discards_the_undone_clip(wd, tmp_path, monkeypatch):
    _pub(wd, tmp_path, b"v1")
    history.snapshot(wd, 1, "manual")
    _edit_end(wd)
    # The edit's clip went missing from the entry (e.g. deleted by hand): undo renders from the restored files.
    _pub(wd, tmp_path, b"v2")
    (wd.history_dir / "1" / "1" / "video.mp4").unlink()
    history.close(wd, 1)

    def fake_render(w, i):
        assert w.recipe(i).read_text(encoding="utf-8") == _recipe().model_dump_json(indent=2)
        return _pub(w, tmp_path, b"v1 again", i)
    monkeypatch.setattr(render, "render_clip", fake_render)
    mp4 = history.undo(wd, 1)
    assert mp4.read_bytes() == b"v1 again"
    assert [p.read_bytes() for p in wd.output_dir.glob("*.mp4")] == [b"v1 again"]
    assert _previous(wd) == [] and history.steps(wd, 1) == 0


def test_undo_twice_goes_back_two_steps(wd, tmp_path, no_render):
    _pub(wd, tmp_path, b"v1")
    history.snapshot(wd, 1, "manual")
    _edit_end(wd, end=8.0)
    _pub(wd, tmp_path, b"v2")
    history.close(wd, 1)
    history.snapshot(wd, 1, "agent")
    _edit_end(wd, end=7.0)
    _pub(wd, tmp_path, b"v3")
    history.close(wd, 1)

    assert history.undo(wd, 1).read_bytes() == b"v2"
    assert Recipe.model_validate_json(wd.recipe(1).read_text(encoding="utf-8")).spans[0].end == 8.0
    assert history.undo(wd, 1).read_bytes() == b"v1"
    assert Recipe.model_validate_json(wd.recipe(1).read_text(encoding="utf-8")).spans[0].end == 9.0
    assert history.steps(wd, 1) == 0
    assert [p.read_bytes() for p in wd.output_dir.glob("*.mp4")] == [b"v1"]


def test_undo_without_history_raises(wd, tmp_path):
    _pub(wd, tmp_path, b"v1")
    with pytest.raises(HistoryError):
        history.undo(wd, 1)


def test_undo_failure_leaves_files(wd, tmp_path, monkeypatch, no_render):
    _pub(wd, tmp_path, b"v1")
    history.snapshot(wd, 1, "manual")
    _edit_end(wd)
    _pub(wd, tmp_path, b"v2")
    history.close(wd, 1)
    recipe1, moments1 = wd.recipe(1).read_text(encoding="utf-8"), wd.moments.read_text(encoding="utf-8")

    def locked(src, dst):
        raise OutputError("in use")
    monkeypatch.setattr(output, "move_across", locked)
    with pytest.raises(OutputError):
        history.undo(wd, 1)
    assert wd.recipe(1).read_text(encoding="utf-8") == recipe1
    assert wd.moments.read_text(encoding="utf-8") == moments1
    assert history.steps(wd, 1) == 1
    assert (wd.history_dir / "1" / "1" / "video.mp4").read_bytes() == b"v1"
    assert _current(wd).read_bytes() == b"v2"
    assert not list(wd.dir.rglob(".*.tmp"))


def test_rollback_restores_json_and_drops_entry(wd, tmp_path):
    _pub(wd, tmp_path, b"v1")
    recipe0, moment0 = wd.recipe(1).read_text(encoding="utf-8"), _moment(wd, 1)
    history.snapshot(wd, 1, "manual")
    _edit_end(wd)
    history.rollback(wd, 1)
    assert wd.recipe(1).read_text(encoding="utf-8") == recipe0 and _moment(wd, 1) == moment0
    assert history.steps(wd, 1) == 0
    assert _current(wd).read_bytes() == b"v1"


def test_prune_drops_unchanged_agent_entries(wd, tmp_path):
    _pub(wd, tmp_path, b"a1", i=1)
    _pub(wd, tmp_path, b"b1", i=2)
    history.snapshot(wd, 1, "agent")
    history.snapshot(wd, 2, "agent")
    _write_recipe(wd, 2, _recipe(2, end=7.0))
    assert history.prune(wd) == [2]
    assert history.steps(wd, 1) == 0 and history.steps(wd, 2) == 1
    assert history_entries.replaced_slot(wd, 2) is None  # closed


def test_prune_keeps_entries_holding_a_video(wd, tmp_path):
    _pub(wd, tmp_path, b"a1")
    history.snapshot(wd, 1, "agent")
    _pub(wd, tmp_path, b"a2")  # re-rendered with the same files
    assert history.prune(wd) == [1]
    assert history.steps(wd, 1) == 1


def test_finish_keeps_only_pre_review_version(wd, tmp_path):
    v1 = _pub(wd, tmp_path, b"v1")
    for k, data in enumerate((b"v2", b"v3", b"v4")):
        history.snapshot(wd, 1, "manual")
        _edit_end(wd, end=8.0 - k)
        _pub(wd, tmp_path, data)
        history.close(wd, 1)
    moved = history.finish(wd)
    prev = wd.output_dir / "previous"
    assert moved == [prev / f"{v1.stem}.v1.mp4"]
    assert [(p.name, p.read_bytes()) for p in _previous(wd)] == [(f"{v1.stem}.v1.mp4", b"v1")]
    assert not wd.history_dir.exists()
    assert _current(wd).read_bytes() == b"v4"


def test_finish_after_a_title_change_keeps_the_first_replaced_video(wd, tmp_path):
    _pub(wd, tmp_path, b"v1")
    history.snapshot(wd, 1, "manual")
    _write_recipe(wd, 1, _recipe(title="Autre titre"))
    output.retitle(wd, 1)
    history.close(wd, 1)
    history.snapshot(wd, 1, "manual")
    _pub(wd, tmp_path, b"v2")
    history.close(wd, 1)
    history.finish(wd)
    assert [(p.name, p.read_bytes()) for p in _previous(wd)] == [("01_autre-titre.v1.mp4", b"v1")]


def test_finish_without_history_is_noop(wd, tmp_path):
    _pub(wd, tmp_path, b"v1")
    assert history.finish(wd) == []
    assert _previous(wd) == [] and not wd.history_dir.exists()


def _fail_final_move(monkeypatch):
    """The publish's last step (the new clip renamed onto its name) fails, e.g. blocked by an antivirus."""
    def blocked(src, dst):
        raise OutputError("blocked")
    monkeypatch.setattr(output, "_move", blocked)


def test_rollback_after_failed_publish_puts_the_clip_back(wd, tmp_path, monkeypatch):
    v1 = _pub(wd, tmp_path, b"v1")
    record = load_rendered(wd).clips[1]
    history.snapshot(wd, 1, "manual")
    _edit_end(wd)
    _fail_final_move(monkeypatch)
    with pytest.raises(OutputError):
        _pub(wd, tmp_path, b"v2")
    assert not v1.exists()  # set aside in the entry by the failed publish
    history.rollback(wd, 1)
    assert v1.read_bytes() == b"v1"
    assert load_rendered(wd).clips[1] == record
    assert history.steps(wd, 1) == 0 and _previous(wd) == []


def test_undo_failed_render_puts_the_clip_and_its_record_back(wd, tmp_path, monkeypatch):
    _pub(wd, tmp_path, b"v1")
    history.snapshot(wd, 1, "manual")
    _edit_end(wd)
    _pub(wd, tmp_path, b"v2")
    (wd.history_dir / "1" / "1" / "video.mp4").unlink()
    history.close(wd, 1)
    record, recipe1 = load_rendered(wd).clips[1], wd.recipe(1).read_text(encoding="utf-8")

    def failing_render(w, i):
        _fail_final_move(monkeypatch)
        return _pub(w, tmp_path, b"v1 again", i)
    monkeypatch.setattr(render, "render_clip", failing_render)
    with pytest.raises(OutputError):
        history.undo(wd, 1)
    assert load_rendered(wd).clips[1] == record and Path(record.mp4).read_bytes() == b"v2"
    assert wd.recipe(1).read_text(encoding="utf-8") == recipe1
    assert history.steps(wd, 1) == 1 and history_entries.replaced_slot(wd, 1) is None
    assert not (wd.history_dir / "1" / "1" / "video.mp4").exists()


def test_finish_puts_back_a_clip_left_by_a_failed_undo(wd, tmp_path, monkeypatch, no_render):
    _pub(wd, tmp_path, b"v1")
    history.snapshot(wd, 1, "manual")
    _edit_end(wd)
    v2 = _pub(wd, tmp_path, b"v2")
    history.close(wd, 1)
    real = output.move_across

    def held(src, dst):
        if src.name in ("video.mp4", "undone.mp4"):
            raise OutputError("in use")
        real(src, dst)
    monkeypatch.setattr(output, "move_across", held)
    with pytest.raises(OutputError):
        history.undo(wd, 1)
    assert not v2.exists()  # only in the entry now
    monkeypatch.setattr(output, "move_across", real)
    history.finish(wd)
    assert v2.read_bytes() == b"v2" and _current(wd) == v2
    assert [p.read_bytes() for p in _previous(wd)] == [b"v1"]
    assert not wd.history_dir.exists()


def test_finish_refuses_when_a_left_clip_cannot_go_back(wd, tmp_path, monkeypatch, no_render):
    _pub(wd, tmp_path, b"v1")
    history.snapshot(wd, 1, "manual")
    _edit_end(wd)
    v2 = _pub(wd, tmp_path, b"v2")
    history.close(wd, 1)
    (wd.history_dir / "1" / "1" / "undone.mp4").write_bytes(b"v2 copy")  # its path is taken: cannot go back
    with pytest.raises(OutputError):
        history.finish(wd)
    assert (wd.history_dir / "1" / "1" / "undone.mp4").read_bytes() == b"v2 copy"
    assert v2.read_bytes() == b"v2"
