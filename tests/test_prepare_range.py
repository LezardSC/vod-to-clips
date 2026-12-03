"""`prepare` on part of the VOD, with the streamer's instructions (the 20 s test VOD)."""

import json

import pytest

from factory import prepare, transcribe
from factory.cli import main
from factory.paths import WorkDir


class Calls:
    """Fake Whisper: the main pass writes one segment per call, pieces return one word; both are logged."""

    def __init__(self):
        self.main, self.pieces = [], []

    def transcribe(self, wav, out, model="large-v3", language="en", start=0.0, end=None):
        self.main.append((start, end))
        out.write_text(json.dumps({"model": "fake", "device": "cpu", "segments": [
            {"start": start + 1, "end": start + 1.5, "text": "salut",
             "words": [{"start": start + 1, "end": start + 1.5, "word": " salut", "prob": 0.9}]}]}))
        return "cpu"

    def window(self, wav, start, end, language, model="large-v3"):
        self.pieces.append((start, end))
        return []


@pytest.fixture
def calls(monkeypatch):
    c = Calls()
    monkeypatch.setattr(transcribe, "transcribe", c.transcribe)
    monkeypatch.setattr(transcribe, "transcribe_window", c.window)
    return c


@pytest.fixture
def steps(monkeypatch):
    """Counts how many times each slow step really ran."""
    ran = {}
    for name in ("chat", "align", "hints", "timeline"):
        real = prepare._STEP_FUNCS[name]

        def counted(r, real=real, name=name):
            ran[name] = ran.get(name, 0) + 1
            return real(r)

        monkeypatch.setitem(prepare._STEP_FUNCS, name, counted)
    return ran


def _run(vod, tmp_path, span=None, instructions=None):
    wd = WorkDir(vod, root=tmp_path)
    prepare.run(vod, wd, None, None, [], span=span, instructions=instructions)
    return wd


def _first_header(wd) -> str:
    return sorted(wd.timeline_dir.glob("chunk_*.md"))[0].read_text(encoding="utf-8").splitlines()[0]


def test_ranged_prepare_transcribes_only_the_range(mono_track_vod, tmp_path, calls):
    wd = _run(mono_track_vod, tmp_path, span=(10, None))
    assert calls.main == [(10, 20.0)]
    assert wd.meta("transcribe")["intervals"] == [[10, 20.0]]
    assert wd.selection() == (10, 20.0)
    assert wd.meta("timeline")["range"] == [10, 20.0] and wd.meta("hints")["range"] == [10, 20.0]
    assert "00:00:10" in _first_header(wd)


def test_wider_reopen_transcribes_only_the_missing_piece(mono_track_vod, tmp_path, calls, steps):
    _run(mono_track_vod, tmp_path, span=(10, None))
    wd = _run(mono_track_vod, tmp_path, span=(5, None))
    assert calls.main == [(10, 20.0)] and calls.pieces == [(2.0, 13.0)]
    assert wd.meta("transcribe")["intervals"] == [[5, 20.0]]
    assert steps.get("chat") == 1 and steps.get("align") == 1  # only the first run
    assert steps["hints"] == 2 and steps["timeline"] == 2
    assert wd.language() == "en"


def test_narrower_reopen_rebuilds_only_hints_and_timeline(mono_track_vod, tmp_path, calls, steps):
    _run(mono_track_vod, tmp_path)
    wd = _run(mono_track_vod, tmp_path, span=(12, 18))
    assert calls.main == [(0.0, None)] and calls.pieces == []
    assert wd.selection() == (12, 18)
    assert wd.meta("timeline")["range"] == [12, 18] and steps["timeline"] == 2


def test_reopen_with_empty_fields_keeps_everything(mono_track_vod, tmp_path, calls, steps):
    _run(mono_track_vod, tmp_path, span=(10, None), instructions="que les fous rires")
    wd = _run(mono_track_vod, tmp_path)
    assert calls.main == [(10, 20.0)] and calls.pieces == []
    assert wd.selection() == (10, 20.0)
    assert wd.instructions.read_text(encoding="utf-8") == "que les fous rires"
    assert steps["timeline"] == 1 and steps["hints"] == 1


def test_old_work_dir_reopens_without_work(mono_track_vod, tmp_path, calls, steps):
    wd = _run(mono_track_vod, tmp_path)
    st = json.loads(wd.state.read_text(encoding="utf-8"))
    for step in ("transcribe", "hints", "timeline"):  # what a work dir from before 0.5.1 looks like
        st[step].pop("intervals", None)
        st[step].pop("range", None)
    wd.state.write_text(json.dumps(st), encoding="utf-8")
    _run(mono_track_vod, tmp_path)
    assert calls.main == [(0.0, None)] and calls.pieces == []
    assert steps["timeline"] == 1 and wd.selection() is None


def test_instructions_file_written_verbatim(mono_track_vod, tmp_path, calls):
    text = '-- "50%" & co\nline 2'
    wd = _run(mono_track_vod, tmp_path, instructions=text)
    assert wd.instructions.read_text(encoding="utf-8") == text
    _run(mono_track_vod, tmp_path, instructions="other")
    assert wd.instructions.read_text(encoding="utf-8") == "other"
    _run(mono_track_vod, tmp_path, instructions=None)
    assert wd.instructions.read_text(encoding="utf-8") == "other"


@pytest.mark.parametrize("span", [(15, 5), (0, 99), (20, None), (5, 5)])
def test_prepare_rejects_bad_range(mono_track_vod, tmp_path, calls, span):
    wd = WorkDir(mono_track_vod, root=tmp_path)
    with pytest.raises(prepare.RangeError, match="0:00:20"):
        prepare.run(mono_track_vod, wd, None, None, [], span=span)
    assert calls.main == [] and wd.selection() is None and not wd.is_done("transcribe")


def test_cli_prepare_bad_range_exits_2(mono_track_vod, tmp_path, calls, capsys):
    assert main(["prepare", str(mono_track_vod), "--from", "30"], work_root=tmp_path) == 2
    assert "0:00:20" in capsys.readouterr().err


def test_cli_instructions_flag_takes_dash_text(mono_track_vod, tmp_path, calls):
    assert main(["prepare", str(mono_track_vod), "--from", "10", "--instructions=-x \"y\""], work_root=tmp_path) == 0
    wd = WorkDir(mono_track_vod, root=tmp_path)
    assert wd.instructions.read_text(encoding="utf-8") == '-x "y"' and wd.selection() == (10, 20.0)


def test_duration_command_needs_no_work_dir(mono_track_vod, tmp_path, capsys):
    assert main(["duration", str(mono_track_vod)], work_root=tmp_path) == 0
    assert float(capsys.readouterr().out.strip()) == pytest.approx(20.0, abs=0.1)
    assert not any(tmp_path.iterdir())


def test_check_moments_rejects_uncovered_moment(mono_track_vod, tmp_path, calls, capsys):
    from conftest import moment_dict
    wd = _run(mono_track_vod, tmp_path, span=(10, None))
    wd.moments.write_text(json.dumps({"vod": "x", "moments": [moment_dict(1, 2.0, 8.0)]}))
    assert main(["check", "moments", str(mono_track_vod)], work_root=tmp_path) == 2
    assert "1" in capsys.readouterr().err
    wd.moments.write_text(json.dumps({"vod": "x", "moments": [moment_dict(1, 11.0, 18.0)]}))
    assert main(["check", "moments", str(mono_track_vod)], work_root=tmp_path) == 0


def test_summary_names_the_processed_part(mono_track_vod, tmp_path, calls, monkeypatch):
    monkeypatch.delenv("FACTORY_LANG", raising=False)
    wd = WorkDir(mono_track_vod, root=tmp_path)
    assert "Processed part" not in prepare.summary(prepare.run(mono_track_vod, wd, None, None, []))
    s = prepare.run(mono_track_vod, wd, None, None, [], span=(10, None))
    assert "Processed part: 0:00:10 → 0:00:20" in prepare.summary(s)
