import subprocess
from pathlib import Path

import pytest

from factory import config
from factory.paths import WorkDir, local_path, native_path, open_path, vod_date
from factory.schemas import SchemaError


@pytest.mark.parametrize(
    "raw",
    ["d:/vods/a.mp4", "D:\\vods\\a.mp4", "/mnt/d/vods/a.mp4", "'d:/vods/a.mp4'", '"D:/vods/a.mp4"'],
)
def test_local_path(raw, monkeypatch):
    monkeypatch.setattr(config, "IS_WINDOWS", False)
    monkeypatch.setattr(config, "IS_WSL", True)
    assert local_path(raw) == Path("/mnt/d/vods/a.mp4")


def test_local_path_keeps_linux_paths(monkeypatch):
    monkeypatch.setattr(config, "IS_WINDOWS", False)
    assert local_path("/home/x/v.mp4") == Path("/home/x/v.mp4")


def test_vod_date_from_name():
    assert vod_date(Path("/mnt/d/vods/2026-10-21_14-11-18.mp4")) == "2026-10-21"


def test_vod_date_falls_back_to_mtime(tmp_path):
    f = tmp_path / "clip.mp4"
    f.write_bytes(b"")
    import datetime as dt

    assert vod_date(f) == dt.date.fromtimestamp(f.stat().st_mtime).isoformat()


def test_workdir_state_roundtrip(tmp_path):
    wd = WorkDir(Path("/x/2026-10-20_a.mp4"), root=tmp_path)
    assert not wd.is_done("transcribe")
    wd.mark_done("transcribe", model="large-v3")
    again = WorkDir(Path("/x/2026-10-20_a.mp4"), root=tmp_path)
    assert again.is_done("transcribe")
    assert again.meta("transcribe")["model"] == "large-v3"
    assert wd.output_dir == config.CLIPS_ROOT / "2026-10-20"
    assert wd.dir == tmp_path / "2026-10-20_a"


def test_existing_workdir_finds_a_cache_and_creates_none(tmp_path):
    vod = Path("/x/2026-10-20_a.mp4")
    assert WorkDir.existing(vod, root=tmp_path) is None
    assert list(tmp_path.iterdir()) == []
    assert WorkDir.existing(vod, root=tmp_path / "missing") is None and not (tmp_path / "missing").exists()
    made = WorkDir(vod, root=tmp_path)
    assert WorkDir.existing(vod, root=tmp_path).dir == made.dir


def test_existing_workdir_ignores_a_same_name_cache_of_another_vod(tmp_path):
    a, b = tmp_path / "a" / "vod.mp4", tmp_path / "b" / "vod.mp4"
    for f, size in ((a, 10), (b, 20)):
        f.parent.mkdir()
        f.write_bytes(b"x" * size)
    WorkDir(a, root=tmp_path / "work")
    assert WorkDir.existing(b, root=tmp_path / "work") is None
    assert [d.name for d in (tmp_path / "work").iterdir()] == ["vod"]


def test_workdir_reset(tmp_path):
    wd = WorkDir(Path("/x/2026-10-20_a.mp4"), root=tmp_path)
    wd.mark_done("chat")
    wd.reset("chat")
    assert not wd.is_done("chat")


def test_same_name_different_vods_get_separate_workdirs(tmp_path):
    a, b = tmp_path / "a" / "vod.mp4", tmp_path / "b" / "vod.mp4"
    a.parent.mkdir()
    b.parent.mkdir()
    a.write_bytes(b"x" * 10)
    b.write_bytes(b"y" * 20)
    root = tmp_path / "work"
    wa, wb = WorkDir(a, root=root), WorkDir(b, root=root)
    assert wa.dir != wb.dir
    wa.mark_done("probe")
    assert not wb.is_done("probe")
    assert WorkDir(a, root=root).dir == wa.dir
    assert WorkDir(b, root=root).dir == wb.dir


def test_moved_vod_keeps_its_workdir(tmp_path):
    a = tmp_path / "vod.mp4"
    a.write_bytes(b"x" * 10)
    root = tmp_path / "work"
    wd = WorkDir(a, root=root)
    moved = tmp_path / "elsewhere" / "vod.mp4"
    moved.parent.mkdir()
    a.rename(moved)
    assert WorkDir(moved, root=root).dir == wd.dir


def test_legacy_workdir_without_fingerprint_is_adopted(tmp_path):
    a = tmp_path / "vod.mp4"
    a.write_bytes(b"x" * 10)
    root = tmp_path / "work"
    (root / "vod").mkdir(parents=True)
    (root / "vod" / "state.json").write_text("{}")
    assert WorkDir(a, root=root).dir == root / "vod"


def test_local_path_converts_drive_under_wsl(monkeypatch):
    monkeypatch.setattr(config, "IS_WINDOWS", False)
    monkeypatch.setattr(config, "IS_WSL", True)
    assert local_path("d:/vods/a.mp4") == Path("/mnt/d/vods/a.mp4")


def test_local_path_keeps_drive_on_windows(monkeypatch):
    monkeypatch.setattr(config, "IS_WINDOWS", True)
    monkeypatch.setattr(config, "IS_WSL", False)  # detected True when the suite runs under WSL
    assert str(local_path("D:\\Mes VODs\\été.mp4")) == "D:\\Mes VODs\\été.mp4"


def test_native_path_is_plain_str_on_windows(monkeypatch):
    monkeypatch.setattr(config, "IS_WINDOWS", True)
    monkeypatch.setattr(config, "IS_WSL", False)  # detected True when the suite runs under WSL

    def no_wslpath(*a, **k):
        raise AssertionError("wslpath must not run on Windows")

    monkeypatch.setattr(subprocess, "run", no_wslpath)
    assert native_path(Path("C:/x/y.mp4")) == str(Path("C:/x/y.mp4"))


def test_open_path_uses_startfile_on_windows(monkeypatch):
    opened = []
    monkeypatch.setattr(config, "IS_WINDOWS", True)
    monkeypatch.setattr("os.startfile", opened.append, raising=False)
    open_path(Path("C:/x/index.html"))
    assert opened == [Path("C:/x/index.html")]


def test_open_path_uses_explorer_under_wsl(monkeypatch):
    calls = []
    monkeypatch.setattr(config, "IS_WINDOWS", False)
    monkeypatch.setattr(config, "IS_WSL", True)
    monkeypatch.setattr("factory.paths.native_path", lambda p: "D:\\clips\\index.html")
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)))
    open_path(Path("/mnt/d/clips/index.html"))
    assert calls == [(["explorer.exe", "D:\\clips\\index.html"], {"check": False})]


def test_workdir_name_is_filesystem_safe(tmp_path):
    long_name = "é" * 10 + "_" + "x" * 200 + ".mp4"
    for name in (long_name, 'Partie 1: "Cités" ?.mp4', "trailing dot..mp4"):
        wd = WorkDir(Path("/x") / name, root=tmp_path)
        assert wd.dir.parent == tmp_path and wd.dir.is_dir()
        assert len(wd.dir.name) <= 80 and not set(wd.dir.name) & set(r'<>:"/\|?*')
        assert not wd.dir.name.endswith((".", " "))


def test_workdir_keeps_plain_names(tmp_path):
    assert WorkDir(Path("/x/2026-10-22_21-01-35 Été.mp4"), root=tmp_path).dir.name == "2026-10-22_21-01-35 Été"


def test_existing_long_named_cache_is_still_found(tmp_path):
    stem = "stream_" + "x" * 80
    legacy = tmp_path / "work" / stem  # made before names were cut to 60 characters
    legacy.mkdir(parents=True)
    (legacy / "info.json").write_text("{}")
    vod = tmp_path / f"{stem}.mp4"
    vod.write_bytes(b"x")
    assert WorkDir(vod, root=tmp_path / "work").dir == legacy


def test_old_work_dir_language_is_french(tmp_path):
    # Work dirs prepared before the language was recorded are all the owner's French VODs.
    vod = tmp_path / "2026-10-20_old.mp4"
    vod.write_bytes(b"x")
    wd = WorkDir(vod, root=tmp_path / "work")
    wd.mark_done("transcribe", source="mix")
    assert wd.language() == "fr"
    wd.mark_done("transcribe", source="mix", language="en")
    assert wd.language() == "en"


def test_unknown_work_dir_language_is_a_clear_error(tmp_path):
    vod = tmp_path / "2026-10-20_old.mp4"
    vod.write_bytes(b"x")
    wd = WorkDir(vod, root=tmp_path / "work")
    wd.mark_done("transcribe", source="mix", language="xx")
    with pytest.raises(SchemaError, match=r"unsupported clip language 'xx' in .*state\.json \(supported: en, fr\)"):
        wd.language()


def test_unreadable_state_is_a_clear_error(tmp_path):
    wd = WorkDir(Path("/x/2026-10-20_a.mp4"), root=tmp_path)
    wd.state.write_text('{"probe": {"do', encoding="utf-8")
    with pytest.raises(SchemaError, match="state.json"):
        wd.is_done("probe")


def test_state_is_written_without_a_temporary_file_left(tmp_path):
    wd = WorkDir(Path("/x/2026-10-20_a.mp4"), root=tmp_path)
    wd.mark_done("probe")
    assert [p.name for p in wd.dir.iterdir() if p.name.endswith(".tmp")] == []


def test_local_path_keeps_drive_like_text_on_linux(monkeypatch):
    monkeypatch.setattr(config, "IS_WINDOWS", False)
    monkeypatch.setattr(config, "IS_WSL", False)
    assert local_path("d:/vods/a.mp4") == Path("d:/vods/a.mp4")


def test_native_path_is_plain_str_on_linux(monkeypatch):
    monkeypatch.setattr(config, "IS_WINDOWS", False)
    monkeypatch.setattr(config, "IS_WSL", False)

    def no_wslpath(*a, **k):
        raise AssertionError("wslpath must not run on native Linux")

    monkeypatch.setattr(subprocess, "run", no_wslpath)
    assert native_path(Path("/home/u/clips/a.mp4")) == str(Path("/home/u/clips/a.mp4"))


def test_open_path_uses_xdg_open_on_linux(monkeypatch):
    calls = []
    monkeypatch.setattr(config, "IS_WINDOWS", False)
    monkeypatch.setattr(config, "IS_WSL", False)
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: calls.append(cmd))
    open_path(Path("/home/u/clips/index.html"))
    assert calls == [["xdg-open", str(Path("/home/u/clips/index.html"))]]
