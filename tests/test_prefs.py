import json

import pytest

from conftest import FIXTURES, moment_dict
from factory import config, prefs
from factory.cli import main
from factory.paths import WorkDir
from factory.prefs import LayoutPrefs, Preferences, load_prefs


@pytest.fixture
def wd(mono_track_vod, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CLIPS_ROOT", tmp_path / "clips")
    monkeypatch.setattr(config, "PREFS_FILE", None)
    return WorkDir(mono_track_vod, root=tmp_path / "work")


def _run(wd, tmp_path, *args):
    return main([*args[:1], str(wd.vod), *args[1:]], work_root=tmp_path / "work")


def _moments(wd):
    wd.moments.write_text(json.dumps({"vod": wd.vod.name, "moments": [moment_dict(1, start=1.0, end=6.0)]}))


def test_defaults_match_the_shared_fixture():
    assert Preferences().model_dump() == json.loads((FIXTURES / "prefs_defaults.json").read_text())


def test_partial_and_invalid_fields_fall_back(tmp_path):
    f = tmp_path / "p.json"
    f.write_text(json.dumps({"subtitles": {"size": 999, "font": "anton", "words": 4}, "layout": "x",
                             "editing": {"cuts": False}, "unknown": 1}))
    p = load_prefs(f)
    assert p.subtitles.size == 100 and p.subtitles.words == 4
    assert p.layout == LayoutPrefs()
    assert p.editing.cuts is False and p.editing.zooms is True


def test_unknown_font_falls_back(tmp_path):
    f = tmp_path / "p.json"
    f.write_text(json.dumps({"subtitles": {"font": "comic-sans"}}))
    assert load_prefs(f).subtitles.font == "anton"


def test_corrupt_file_gives_defaults(tmp_path):
    f = tmp_path / "p.json"
    f.write_text("{not json")
    assert load_prefs(f) == Preferences()
    assert load_prefs(None) == Preferences()
    assert load_prefs(tmp_path / "missing.json") == Preferences()


def test_extract_writes_the_snapshot(wd, tmp_path, monkeypatch):
    f = tmp_path / "p.json"
    f.write_text(json.dumps({"editing": {"cuts": False}}))
    monkeypatch.setattr(config, "PREFS_FILE", f)
    _moments(wd)
    assert _run(wd, tmp_path, "extract", "--ids", "1") == 0
    assert wd.prefs().editing.cuts is False
    assert json.loads(wd.preferences.read_text()) == load_prefs(f).model_dump()


def test_only_extract_writes_the_snapshot(wd, tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(prefs, "snapshot", lambda w: calls.append(w))
    monkeypatch.setattr("factory.cli.render_clip", lambda w, i: "stub")
    monkeypatch.setattr("factory.cli.extract", lambda *a, **k: None)
    _moments(wd)
    main(["check", "recipe", str(wd.vod), "1"], work_root=tmp_path / "work")
    _run(wd, tmp_path, "prefs")
    _run(wd, tmp_path, "render", "--ids", "1")
    assert calls == []
    assert _run(wd, tmp_path, "extract", "--ids", "1") == 0
    assert len(calls) == 1


def test_workdir_without_snapshot_uses_defaults(wd, tmp_path, capsys):
    assert wd.prefs() == Preferences()
    assert _run(wd, tmp_path, "prefs") == 0
    out = capsys.readouterr().out
    assert out.rstrip().endswith("snapshot: no")
    assert json.loads(out[:out.rindex("snapshot:")]) == Preferences().model_dump()
