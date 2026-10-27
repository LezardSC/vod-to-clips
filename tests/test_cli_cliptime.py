import json

from factory.cli import main
from factory.paths import WorkDir
from factory.schemas import Recipe, Span


def _wd(vod, tmp_path):
    wd = WorkDir(vod, root=tmp_path)
    recipe = Recipe(moment_id=1, spans=[Span(start=100, end=110), Span(start=200, end=220)], hook="h",
                    post_title="t", post_description="d")
    wd.recipe(1).parent.mkdir(parents=True, exist_ok=True)
    wd.recipe(1).write_text(recipe.model_dump_json(), encoding="utf-8")
    return wd


def test_cliptime_prints_vod_times(mono_track_vod, tmp_path, capsys):
    _wd(mono_track_vod, tmp_path)
    assert main(["cliptime", str(mono_track_vod), "1", "0:05", "0:10"], work_root=tmp_path) == 0
    out = capsys.readouterr().out.splitlines()
    assert "105.00 s (part 1 of 2)" in out[0]
    assert "200.00 s (part 2 of 2) at a cut (part 1 ends 110.00 s)" in out[1]
    assert out[-1] == "clip length: 30.00 s"


def test_cliptime_past_end_errors(mono_track_vod, tmp_path, capsys):
    _wd(mono_track_vod, tmp_path)
    assert main(["cliptime", str(mono_track_vod), "1", "0:31"], work_root=tmp_path) == 2
    assert "30.0" in capsys.readouterr().err
