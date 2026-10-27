import pytest

from factory.cli import main
from factory.paths import WorkDir
from conftest import moment_dict
from tests.test_cli_layouts import write_moments


def test_prepare_rejects_unknown_force_step(mono_track_vod, tmp_path, capsys):
    assert main(["prepare", str(mono_track_vod), "--force", "transcrire"], work_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert "transcrire" in err and "transcribe" in err and "timeline" in err


def test_layouts_rejects_unknown_force_step(mono_track_vod, tmp_path, capsys):
    assert main(["layouts", str(mono_track_vod), "--force", "nope"], work_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert "nope" in err and "layouts" in err


@pytest.mark.parametrize("cmd", ["extract", "render"])
def test_unknown_moment_id_is_a_sentence(cmd, mono_track_vod, tmp_path, capsys):
    write_moments(WorkDir(mono_track_vod, root=tmp_path), [moment_dict(1, 1, 5)])
    assert main([cmd, str(mono_track_vod), "--ids", "1,9"], work_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert "9" in err and "unknown" in err and "Traceback" not in err


def test_non_numeric_ids_is_a_sentence(mono_track_vod, tmp_path, capsys):
    write_moments(WorkDir(mono_track_vod, root=tmp_path), [moment_dict(1, 1, 5)])
    assert main(["extract", str(mono_track_vod), "--ids", "1,abc"], work_root=tmp_path) == 2
    assert "abc" in capsys.readouterr().err


def test_subs_unknown_moment_id_is_a_sentence(mono_track_vod, tmp_path, capsys):
    write_moments(WorkDir(mono_track_vod, root=tmp_path), [moment_dict(1, 1, 5)])
    assert main(["subs", str(mono_track_vod), "9"], work_root=tmp_path) == 2
    assert "unknown" in capsys.readouterr().err


def test_frames_makes_labelled_contact_sheets(mono_track_vod, tmp_path, capsys):
    WorkDir(mono_track_vod, root=tmp_path)
    assert main(["frames", str(mono_track_vod), "2", "14", "--every", "3"], work_root=tmp_path) == 0
    out = capsys.readouterr().out
    assert "sheet_1.jpg" in out and "from 2 s to 11 s" in out
    assert (WorkDir(mono_track_vod, root=tmp_path).dir / "frames" / "2-14" / "sheet_1.jpg").exists()


def test_frames_rejects_an_empty_period(mono_track_vod, tmp_path, capsys):
    WorkDir(mono_track_vod, root=tmp_path)
    assert main(["frames", str(mono_track_vod), "5", "5"], work_root=tmp_path) == 2
    assert "--every" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [["check", "moments", "VOD"], ["render", "VOD", "--ids", "1"],
                                  ["frames", "VOD", "2", "4"], ["demo-snapshot", "VOD"]])
def test_commands_other_than_prepare_need_a_cache_and_make_none(argv, mono_track_vod, tmp_path, capsys):
    assert main([str(mono_track_vod) if a == "VOD" else a for a in argv], work_root=tmp_path) == 2
    assert "prepare" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_force_utf8_reconfigures_both_streams(monkeypatch):
    import sys

    from factory.cli import _force_utf8

    class Stream:
        def __init__(self):
            self.calls = []

        def reconfigure(self, **kw):
            self.calls.append(kw)

    out, err = Stream(), Stream()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    _force_utf8()
    assert out.calls == [{"encoding": "utf-8"}] and err.calls == [{"encoding": "utf-8"}]


def test_force_utf8_ignores_streams_without_reconfigure(monkeypatch):
    import io
    import sys

    from factory.cli import _force_utf8

    monkeypatch.setattr(sys, "stdout", io.StringIO())
    monkeypatch.setattr(sys, "stderr", object())
    _force_utf8()


def test_unknown_clip_language_is_a_sentence(mono_track_vod, tmp_path, capsys):
    wd = WorkDir(mono_track_vod, root=tmp_path)
    wd.transcript.write_text('{"segments": []}', encoding="utf-8")
    wd.audio_mix.write_bytes(b"x")
    wd.mark_done("transcribe", source="mix", language="xx")
    assert main(["retranscribe", str(mono_track_vod), "1", "2"], work_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert "'xx'" in err and "state.json" in err and "en, fr" in err and "Traceback" not in err
