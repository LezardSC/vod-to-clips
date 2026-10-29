import errno
import json
import os
from pathlib import Path

import pytest

from conftest import recipe_dict
from factory import config, output
from factory.output import OutputError, load_rendered, publish, retire
from factory.paths import WorkDir
from factory.schemas import Recipe


def _recipe(title="Le titre test"):
    return Recipe.model_validate(recipe_dict(spans=[{"start": 1.0, "end": 9.0}], hook="Hook",
                                             post_title=title, post_description="Une description. #test"))


@pytest.fixture
def wd(mono_track_vod, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CLIPS_ROOT", tmp_path / "clips")
    return WorkDir(mono_track_vod, root=tmp_path / "work")


@pytest.fixture
def other_wd(mono_track_vod, tmp_path, wd):
    # Same VOD date, hence the same output folder, but another work dir.
    return WorkDir(mono_track_vod, root=tmp_path / "work2")


def _pub(wd, tmp_path, data, title="Le titre test", i=1):
    video, png = tmp_path / "clip.mp4", tmp_path / "safezone.png"
    video.write_bytes(data)
    png.write_bytes(b"png" + data)
    return publish(wd, i, video, png, _recipe(title))


def test_publish_first_time_writes_current_files(wd, tmp_path):
    out = _pub(wd, tmp_path, b"one")
    assert out == wd.output_dir / "01_le-titre-test.mp4"
    assert out.read_bytes() == b"one"
    assert out.with_suffix(".txt").read_text(encoding="utf-8") == "Le titre test\n\nUne description. #test\n"
    assert (wd.output_dir / "01_le-titre-test_safezone.png").exists()
    assert load_rendered(wd).clips[1].mp4 == str(out)
    assert not (wd.output_dir / "previous").exists()


def test_publish_again_moves_old_version_to_previous(wd, tmp_path):
    _pub(wd, tmp_path, b"one")
    _pub(wd, tmp_path, b"two")
    prev = wd.output_dir / "previous"
    assert (prev / "01_le-titre-test.v1.mp4").read_bytes() == b"one"
    assert (prev / "01_le-titre-test.v1.txt").exists()
    assert (prev / "01_le-titre-test.v1_safezone.png").read_bytes() == b"pngone"
    out = _pub(wd, tmp_path, b"three")
    assert (prev / "01_le-titre-test.v2.mp4").read_bytes() == b"two"
    assert out.read_bytes() == b"three"


def test_title_change_renames_and_versions_old_name(wd, tmp_path):
    _pub(wd, tmp_path, b"a", title="A")
    out = _pub(wd, tmp_path, b"b", title="B")
    assert out.name == "01_b.mp4"
    assert (wd.output_dir / "previous" / "01_a.v1.mp4").exists()
    assert not (wd.output_dir / "01_a.mp4").exists()


def test_versions_never_collide_across_vods_same_date(wd, other_wd, tmp_path):
    for w in (wd, other_wd):
        _pub(w, tmp_path, b"x")
        _pub(w, tmp_path, b"y")
    prev = wd.output_dir / "previous"
    assert (prev / "01_le-titre-test.v1.mp4").exists()
    assert (prev / "01_le-titre-test.v2.mp4").exists()
    # wd: x then y; other_wd: x then y. Each overwritten clip survives in previous/ (x, y, x) and the last y is current.
    assert sorted(p.read_bytes() for p in prev.glob("*.mp4")) == [b"x", b"x", b"y"]
    assert (wd.output_dir / "01_le-titre-test.mp4").read_bytes() == b"y"


def test_record_ignores_missing_files(wd, tmp_path):
    out = _pub(wd, tmp_path, b"x")
    out.unlink()
    assert load_rendered(wd).clips == {}
    assert retire(wd, 1) == []


def test_snapshot_holds_recipe_and_subs(wd, tmp_path):
    wd.subs(1).write_text(json.dumps({"edits": []}), encoding="utf-8")
    _pub(wd, tmp_path, b"x")
    c = load_rendered(wd).clips[1]
    assert c.recipe["post_title"] == "Le titre test"
    assert c.subs == {"edits": []}


def test_legacy_record_rebuilt_from_recipes(wd, tmp_path):
    (wd.recipes_dir / "1.json").write_text(json.dumps(recipe_dict(
        spans=[{"start": 1.0, "end": 9.0}], hook="Hook", post_title="Le titre test", post_description="d")))
    wd.output_dir.mkdir(parents=True)
    mp4 = wd.output_dir / "01_le-titre-test.mp4"
    mp4.write_bytes(b"old")
    wd.subs(1).write_text(json.dumps({"moment_id": 1, "censor": [2.0]}), encoding="utf-8")
    assert not wd.rendered.exists()
    c = load_rendered(wd).clips[1]
    # The recipe on disk matches the file name, so it is the rendered one: it becomes the diff baseline.
    assert c.mp4 == str(mp4) and c.recipe["post_title"] == "Le titre test" and c.recipe["spans"][0]["end"] == 9.0
    assert c.subs == {"moment_id": 1, "censor": [2.0]}
    assert wd.rendered.exists()


def test_retire_locked_file_reports_it(wd, tmp_path, monkeypatch):
    _pub(wd, tmp_path, b"x")

    def locked(src, dst):
        raise PermissionError("in use")

    monkeypatch.setattr(output.os, "replace", locked)
    with pytest.raises(OutputError, match="01_le-titre-test.mp4"):
        retire(wd, 1)


def test_publish_across_drives(wd, tmp_path, monkeypatch):
    # The work dir (app data) and the clips folder (Videos) are often on different drives: os.replace cannot cross.
    real = os.replace

    def volume(p):
        return wd.output_dir in Path(p).resolve().parents

    def same_volume_only(src, dst):
        if volume(src) != volume(dst):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        real(src, dst)

    monkeypatch.setattr(output.os, "replace", same_volume_only)
    _pub(wd, tmp_path, b"one")
    out = _pub(wd, tmp_path, b"two")
    assert out.read_bytes() == b"two"
    assert (wd.output_dir / "previous" / "01_le-titre-test.v1.mp4").read_bytes() == b"one"
    assert not list(wd.output_dir.glob(".*partial*"))
    assert not (tmp_path / "clip.mp4").exists()


def test_unreadable_record_is_rebuilt(wd, tmp_path):
    wd.recipe(1).write_text(_recipe().model_dump_json(), encoding="utf-8")
    _pub(wd, tmp_path, b"x")
    wd.rendered.write_text("{", encoding="utf-8")  # cut short by a crash
    assert list(load_rendered(wd).clips) == [1]


def test_failed_publish_leaves_no_half_published_clip(wd, tmp_path, monkeypatch):
    real = os.replace

    def mp4_locked(src, dst):
        if Path(dst).suffix == ".mp4" and "previous" not in Path(dst).parts:
            raise PermissionError("in use")
        real(src, dst)

    monkeypatch.setattr(output.os, "replace", mp4_locked)
    with pytest.raises(OutputError):
        _pub(wd, tmp_path, b"x")
    assert not list(wd.output_dir.glob("*.mp4")) and not list(wd.output_dir.glob(".*partial*"))
    assert load_rendered(wd).clips == {}
