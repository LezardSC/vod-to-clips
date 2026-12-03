"""`factory cover`, and the clip-card trim transcribing what a longer clip needs (the 20 s test VOD)."""

import json

import pytest

from factory import cli, transcribe
from factory.cli import main
from test_cli_edit import _publish_current
from test_render import wd, write_recipe  # noqa: F401  (fixture)


@pytest.fixture
def pieces(monkeypatch):
    calls = []

    def window(wav, start, end, language, model="large-v3"):
        calls.append((start, end))
        return []

    monkeypatch.setattr(transcribe, "transcribe_window", window)
    return calls


def _partly_transcribed(wd, start):
    """The streamer processed only [start, 20] of the VOD."""
    wd.info.write_text(json.dumps({"duration": 20.0, "width": 1920, "height": 1080, "fps": 30.0, "audio_streams": 1}))
    wd.mark_done("transcribe", source="mix", device="cpu", normalized=True, language="fr", intervals=[[start, 20.0]])


def test_cover_command_prints_pieces(wd, tmp_path, pieces, capsys):
    _partly_transcribed(wd, 5.0)
    assert main(["cover", str(wd.vod), "2", "8"], work_root=tmp_path / "work") == 0
    assert capsys.readouterr().out.strip() == "transcribed: 2.0-5.0"
    assert pieces == [(0.0, 8.0)]


def test_cover_command_noop_prints_covered(wd, tmp_path, pieces, capsys):
    _partly_transcribed(wd, 0.0)
    assert main(["cover", str(wd.vod), "2", "8"], work_root=tmp_path / "work") == 0
    assert capsys.readouterr().out.strip() == "covered" and pieces == []


def test_clip_trim_past_the_range_covers_first(wd, tmp_path, pieces, monkeypatch, capsys):
    write_recipe(wd)  # one span, 1 → 9
    _partly_transcribed(wd, 0.8)
    _publish_current(wd, tmp_path)
    order = []
    monkeypatch.setattr(cli, "render_clip", lambda w, i: order.append(("render", list(pieces))) or
                        _publish_current(w, tmp_path, data=b"new"))
    assert main(["edit", str(wd.vod), "1", '{"op":"trim","start":-0.5}'], work_root=tmp_path / "work") == 0
    assert order == [("render", [(0.0, 3.8)])]  # the 0.5 → 0.8 piece, transcribed before the render
