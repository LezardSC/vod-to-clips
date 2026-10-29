import json

import pytest

from conftest import FIXTURES
from factory import chat, prepare, transcribe
from factory.cli import main
from factory.paths import WorkDir


def _fake(wav, out, model="large-v3", language="en"):
    out.write_text(json.dumps({"model": "fake", "device": "cpu", "segments": [
        {"start": 1.0, "end": 3.0, "text": "salut le chat", "words": [
            {"start": 1.0, "end": 1.5, "word": " salut", "prob": 0.9}]},
        {"start": 11.0, "end": 12.0, "text": "ahah", "words": []},
    ]}))
    return "cpu"


@pytest.fixture
def fake_transcribe(monkeypatch):
    monkeypatch.setattr(transcribe, "transcribe", _fake)


def _state(wd):
    return json.loads(wd.state.read_text(encoding="utf-8"))


def _fake_chat(monkeypatch):
    monkeypatch.setattr(chat, "download_chat",
                        lambda vid, out: out.write_bytes((FIXTURES / "chat_sample.json").read_bytes()) or out)


def _chat(wd):
    return prepare.chat_status(wd)


def test_prepare_without_twitch(mono_track_vod, tmp_path, fake_transcribe):
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    wd = WorkDir(mono_track_vod, root=tmp_path)
    chunks = list(wd.timeline_dir.glob("chunk_*.md"))
    assert len(chunks) == 1 and "salut le chat" in chunks[0].read_text(encoding="utf-8")
    assert _state(wd)["chat"]["enabled"] is False and "no Twitch link" in _state(wd)["chat"]["reason"]
    assert json.loads(wd.info.read_text(encoding="utf-8"))["audio_streams"] == 1
    assert not wd.audio_voice.exists()


def test_prepare_two_tracks_uses_voice(two_track_vod, tmp_path, fake_transcribe):
    assert main(["prepare", str(two_track_vod)], work_root=tmp_path) == 0
    wd = WorkDir(two_track_vod, root=tmp_path)
    assert wd.audio_voice.exists() and wd.voice_loudness.exists()
    assert _state(wd)["transcribe"]["source"] == "voice"


def test_prepare_bad_twitch_link_continues(mono_track_vod, tmp_path, fake_transcribe, monkeypatch):
    def unavailable(*a, **k):
        raise chat.ChatUnavailable("VOD expirée")

    monkeypatch.setattr(chat, "download_chat", unavailable)
    rc = main(["prepare", str(mono_track_vod), "--twitch", "https://www.twitch.tv/videos/1"], work_root=tmp_path)
    assert rc == 0
    st = _chat(WorkDir(mono_track_vod, root=tmp_path))
    assert st["enabled"] is False and "expirée" in st["reason"]


def test_prepare_invalid_twitch_url(mono_track_vod, tmp_path, fake_transcribe):
    assert main(["prepare", str(mono_track_vod), "--twitch", "https://example.com"], work_root=tmp_path) == 0
    st = _chat(WorkDir(mono_track_vod, root=tmp_path))
    assert st["enabled"] is False and "not recognised" in st["reason"]


def test_prepare_manual_offset_skips_alignment(mono_track_vod, tmp_path, fake_transcribe, monkeypatch):
    _fake_chat(monkeypatch)
    monkeypatch.setattr(chat, "download_audio", lambda *a: pytest.fail("alignment should be skipped"))
    rc = main(["prepare", str(mono_track_vod), "--twitch", "1234567890", "--offset", "0"], work_root=tmp_path)
    assert rc == 0
    wd = WorkDir(mono_track_vod, root=tmp_path)
    st = _chat(wd)
    assert st["enabled"] is True and st["offset"] == 0
    assert all(m["t"] <= 20.5 for m in json.loads(wd.chat.read_text(encoding="utf-8")))


def test_prepare_skips_cached_transcript(mono_track_vod, tmp_path, fake_transcribe, monkeypatch):
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    monkeypatch.setattr(transcribe, "transcribe", lambda *a, **k: pytest.fail("transcript should be cached"))
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0


def test_force_redoes_step(mono_track_vod, tmp_path, fake_transcribe, monkeypatch):
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    calls = []
    monkeypatch.setattr(transcribe, "transcribe", lambda *a, **k: calls.append(1) or _fake(*a, **k))
    assert main(["prepare", str(mono_track_vod), "--force", "transcribe"], work_root=tmp_path) == 0
    assert calls == [1]


def test_prepare_windows_path(tmp_path, fake_transcribe):
    assert main(["prepare", "d:/does/not/exist.mp4"], work_root=tmp_path) == 2


def test_rerun_with_new_twitch_link_enables_chat(mono_track_vod, tmp_path, fake_transcribe, monkeypatch):
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    _fake_chat(monkeypatch)
    assert main(["prepare", str(mono_track_vod), "--twitch", "1234567890", "--offset", "0"], work_root=tmp_path) == 0
    st = _chat(WorkDir(mono_track_vod, root=tmp_path))
    assert st["enabled"] is True and st["offset"] == 0


def test_rerun_with_manual_offset_after_failed_alignment(mono_track_vod, tmp_path, fake_transcribe, monkeypatch):
    from factory import align
    _fake_chat(monkeypatch)
    monkeypatch.setattr(chat, "download_audio", lambda vid, out: out)
    monkeypatch.setattr(align, "find_offset", lambda *a: align.AlignResult(offset=3.0, confidence=1.1, ok=False))
    link = "1234567890"
    assert main(["prepare", str(mono_track_vod), "--twitch", link], work_root=tmp_path) == 0
    assert _chat(WorkDir(mono_track_vod, root=tmp_path))["enabled"] is False
    monkeypatch.setattr(chat, "download_chat", lambda *a: pytest.fail("chat already downloaded"))
    assert main(["prepare", str(mono_track_vod), "--twitch", link, "--offset", "0"], work_root=tmp_path) == 0
    st = _chat(WorkDir(mono_track_vod, root=tmp_path))
    assert st["enabled"] is True and st["offset"] == 0



def test_legacy_chat_state_is_read_and_not_recomputed(mono_track_vod, tmp_path, fake_transcribe, monkeypatch):
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    wd = WorkDir(mono_track_vod, root=tmp_path)
    st = _state(wd)
    st["chat"] = {"done": True, "enabled": True, "vod_id": "1", "twitch": "1", "offset": 2.5, "messages": 7}
    st["align"] = {"done": True, "confidence": 1.0, "manual": False}
    wd.state.write_text(json.dumps(st))
    wd.chat_raw.write_text("[]")
    assert _chat(wd) == {"enabled": True, "vod_id": "1", "twitch": "1", "offset": 2.5, "messages": 7}
    monkeypatch.setattr(chat, "download_chat", lambda *a: pytest.fail("chat is cached"))
    monkeypatch.setattr(chat, "download_audio", lambda *a: pytest.fail("alignment is cached"))
    assert main(["prepare", str(mono_track_vod), "--twitch", "1", "--offset", "2.5"], work_root=tmp_path) == 0
    assert _state(wd)["align"] == {"done": True, "confidence": 1.0, "manual": False}


def test_prepare_transcribes_a_normalised_copy_and_keeps_the_original(mono_track_vod, tmp_path, monkeypatch):
    seen = {}

    def spy(wav, out, model="large-v3", language="en"):
        seen["wav"] = wav
        return _fake(wav, out)

    monkeypatch.setattr(transcribe, "transcribe", spy)
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    wd = WorkDir(mono_track_vod, root=tmp_path)
    assert seen["wav"] == wd.audio_speech and wd.audio_speech.exists() and wd.audio_mix.exists()
    assert _state(wd)["transcribe"]["normalized"] is True


def test_prepare_reports_each_step_on_stderr(mono_track_vod, tmp_path, fake_transcribe, capsys):
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    err = capsys.readouterr().err
    assert "Transcription" in err and "Analysing" in err
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    assert "Transcription" not in capsys.readouterr().err  # cached steps are silent


@pytest.mark.parametrize("code", ["fr", "en"])
def test_prepare_records_the_language(mono_track_vod, tmp_path, monkeypatch, capsys, code):
    seen = {}

    def spy(wav, out, model="large-v3", language="en"):
        seen["language"] = language
        return _fake(wav, out)

    monkeypatch.setattr(transcribe, "transcribe", spy)
    monkeypatch.setenv("FACTORY_LANG", code)
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    wd = WorkDir(mono_track_vod, root=tmp_path)
    assert seen["language"] == code
    assert wd.meta("transcribe")["language"] == code
    assert f"Clip language: {code}" in capsys.readouterr().out


def test_cached_vod_keeps_its_language(mono_track_vod, tmp_path, monkeypatch, capsys, fake_transcribe):
    monkeypatch.setenv("FACTORY_LANG", "fr")
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    capsys.readouterr()
    monkeypatch.setattr(transcribe, "transcribe", lambda *a, **k: pytest.fail("transcribed again"))
    monkeypatch.setenv("FACTORY_LANG", "en")
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    assert "Clip language: fr" in capsys.readouterr().out


def test_retranscribe_uses_the_vod_language(mono_track_vod, tmp_path, monkeypatch, fake_transcribe):
    monkeypatch.setenv("FACTORY_LANG", "fr")
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    seen = {}

    def spy(wav, start, end, gain=6.0, model="large-v3", language="en"):
        seen["language"] = language
        return []

    monkeypatch.setattr("factory.cli.retranscribe_window", spy)
    monkeypatch.setenv("FACTORY_LANG", "en")
    assert main(["retranscribe", str(mono_track_vod), "1", "3"], work_root=tmp_path) == 0
    assert seen["language"] == "fr"


def _language_spy(monkeypatch):
    seen = []

    def spy(wav, out, model="large-v3", language="en"):
        seen.append(language)
        return _fake(wav, out)

    monkeypatch.setattr(transcribe, "transcribe", spy)
    return seen


def test_forcing_an_earlier_step_keeps_the_vod_language(mono_track_vod, tmp_path, monkeypatch):
    seen = _language_spy(monkeypatch)
    monkeypatch.setenv("FACTORY_LANG", "fr")
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    monkeypatch.setenv("FACTORY_LANG", "en")
    assert main(["prepare", str(mono_track_vod), "--force", "audio"], work_root=tmp_path) == 0
    assert seen == ["fr", "fr"]
    assert WorkDir(mono_track_vod, root=tmp_path).language() == "fr"


def test_forcing_transcribe_takes_the_current_setting(mono_track_vod, tmp_path, monkeypatch):
    # The way to fix a VOD first prepared in the wrong language.
    seen = _language_spy(monkeypatch)
    monkeypatch.setenv("FACTORY_LANG", "en")
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    monkeypatch.setenv("FACTORY_LANG", "fr")
    assert main(["prepare", str(mono_track_vod), "--force", "transcribe"], work_root=tmp_path) == 0
    assert seen == ["en", "fr"]


def test_unreadable_twitch_audio_disables_the_chat_only(mono_track_vod, tmp_path, fake_transcribe, monkeypatch):
    from factory import align, media
    _fake_chat(monkeypatch)
    monkeypatch.setattr(chat, "download_audio", lambda vid, out: out)

    def broken(*a):
        raise media.FfmpegError("ffmpeg", "Invalid data found when processing input")

    monkeypatch.setattr(align, "find_offset", broken)
    assert main(["prepare", str(mono_track_vod), "--twitch", "1234567890"], work_root=tmp_path) == 0
    st = _chat(WorkDir(mono_track_vod, root=tmp_path))
    assert st["enabled"] is False and "Invalid data" in st["reason"]
