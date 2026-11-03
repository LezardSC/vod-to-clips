import json

from factory.cli import main
from factory.output import save_rendered
from factory.revision import prune_subs, recipe_changes, subs_changes
from factory.schemas import ClipFiles, RenderedClips

from conftest import recipe_dict
from test_render import wd, write_recipe  # noqa: F401  (fixture)


def R(spans=((0, 30),), **kw):
    return recipe_dict(spans=[{"start": a, "end": b} for a, b in spans], **kw)


def test_start_moved_three_seconds_earlier():
    assert recipe_changes(R(spans=[(100, 110)]), R(spans=[(97, 110)])) == ["start: 100.00 -> 97.00 (-3.00 s)"]


def test_end_moved_later():
    assert recipe_changes(R(spans=[(100, 110)]), R(spans=[(100, 112.5)])) == ["end: 110.00 -> 112.50 (+2.50 s)"]


def test_identical_recipes_have_no_change():
    assert recipe_changes(R(), R()) == []


def test_cut_moved_and_cut_count():
    old = R(spans=[(3780, 3790), (3794.5, 3800)])
    assert recipe_changes(old, R(spans=[(3780, 3791), (3794.5, 3800)])) == [
        "cut 1: 3790.00-3794.50 -> 3791.00-3794.50"]
    new = R(spans=[(3780, 3790), (3794.5, 3797), (3798, 3800)])
    assert recipe_changes(old, new) == ["cuts: 1 -> 2"]


def test_zoom_moved_lists_removed_and_added():
    old = R(zooms=[{"start": 105, "end": 106}])
    new = R(zooms=[{"start": 107, "end": 108}])
    assert recipe_changes(old, new) == ["zoom -105.00-106.00", "zoom +107.00-108.00"]


def test_popup_added():
    new = R(popups=[{"comment_id": "abc", "at": 5.0}])
    assert recipe_changes(R(), new) == ["popup +abc at 5.00"]


def test_title_change_is_quoted():
    assert recipe_changes(R(post_title="A"), R(post_title="B")) == ['post_title: "A" -> "B"']


def test_hook_and_duration():
    out = recipe_changes(R(hook="a"), R(hook="b", hook_duration=2.0))
    assert out == ['hook: "a" -> "b"', "hook_duration: 3.00 -> 2.00"]


def test_subs_single_fix_added():
    assert subs_changes({"moment_id": 1}, {"moment_id": 1, "fixes": [{"at": 3.0, "text": "pain"}]}) == ['fix +3.00 "pain"']


def test_subs_censor_drop_and_none():
    new = {"moment_id": 1, "censor": [3.0], "drop": [3.5]}
    assert subs_changes(None, new) == ["censor +3.00", "drop +3.50"]
    assert subs_changes(new, None) == ["censor -3.00", "drop -3.50"]
    assert subs_changes(None, None) == []


def _record(wd, **kw):
    mp4 = wd.dir / "c.mp4"
    mp4.write_bytes(b"x")
    save_rendered(wd, RenderedClips(clips={1: ClipFiles(mp4=str(mp4), **kw)}))


def test_diff_without_snapshot_says_so(wd, capsys):  # noqa: F811
    write_recipe(wd)
    _record(wd)
    assert main(["diff", str(wd.vod), "1"], work_root=wd.dir.parent) == 0
    assert capsys.readouterr().out.strip() == "no snapshot: rendered before 0.2.1"


def test_diff_lists_changes_and_no_change(wd, capsys):  # noqa: F811
    write_recipe(wd)
    snap = json.loads(wd.recipe(1).read_text())
    _record(wd, recipe=snap)
    assert main(["diff", str(wd.vod), "1"], work_root=wd.dir.parent) == 0
    assert capsys.readouterr().out.strip() == "no change"
    write_recipe(wd, post_title="Autre")
    wd.subs(1).write_text(json.dumps({"moment_id": 1, "censor": [3.0]}))
    assert main(["diff", str(wd.vod), "1"], work_root=wd.dir.parent) == 0
    assert capsys.readouterr().out.splitlines() == ['post_title: "Le titre test" -> "Autre"', "censor +3.00"]


def test_prune_subs_drops_entries_outside_new_spans(wd):  # noqa: F811
    write_recipe(wd, spans=[{"start": 1.0, "end": 3.2}])
    wd.subs(1).write_text(json.dumps({"moment_id": 1, "fixes": [{"at": 2.0, "text": "salut"}], "censor": [3.5]}))
    removed = prune_subs(wd, 1)
    assert removed == ["censor 3.50 removed"]
    kept = json.loads(wd.subs(1).read_text())
    assert kept["fixes"] == [{"at": 2.0, "text": "salut"}] and kept["censor"] == []


def test_prune_subs_command_then_check_passes(wd, capsys):  # noqa: F811
    write_recipe(wd, spans=[{"start": 1.0, "end": 3.2}])
    wd.subs(1).write_text(json.dumps({"moment_id": 1, "censor": [3.5]}))
    root = wd.dir.parent
    assert main(["prune-subs", str(wd.vod), "1"], work_root=root) == 0
    assert "censor 3.50 removed" in capsys.readouterr().out
    assert main(["check", "subs", str(wd.vod), "1"], work_root=root) == 0


def test_content_zoom_focus_change_is_reported():
    def z(x):
        return R(zooms=[{"start": 105, "end": 106, "target": "content", "focus": {"x": x, "y": 0, "w": 100, "h": 50}}])
    assert recipe_changes(z(0), z(10)) == [
        "zoom -105.00-106.00 content focus 0,0,100,50", "zoom +105.00-106.00 content focus 10,0,100,50"]


def test_prune_subs_drops_streamer_marks_outside_new_spans(wd):  # noqa: F811
    write_recipe(wd, spans=[{"start": 2.3, "end": 9.0}])
    wd.subs(1).write_text(json.dumps({"moment_id": 1, "fixes": [{"at": 2.0, "text": "salue"}],
                                      "streamer": [2.0, 2.5]}))
    assert prune_subs(wd, 1) == ['fix 2.00 "salue" removed']
    kept = json.loads(wd.subs(1).read_text())
    assert kept["fixes"] == [] and kept["streamer"] == [2.5]


def test_prune_subs_writes_when_only_streamer_marks_go(wd):  # noqa: F811
    write_recipe(wd, spans=[{"start": 2.3, "end": 9.0}])
    wd.subs(1).write_text(json.dumps({"moment_id": 1, "streamer": [2.0]}))
    prune_subs(wd, 1)
    assert json.loads(wd.subs(1).read_text())["streamer"] == []
