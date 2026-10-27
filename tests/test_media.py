import pytest

from factory.media import extract_audio, loudness, probe


def test_probe_counts_audio_streams(mono_track_vod, two_track_vod):
    assert probe(mono_track_vod).audio_streams == 1
    assert probe(two_track_vod).audio_streams == 2


def test_probe_video_info(mono_track_vod):
    info = probe(mono_track_vod)
    assert abs(info.duration - 20.0) < 0.1
    assert (info.width, info.height) == (1920, 1080)
    assert abs(info.fps - 30) < 0.01


def test_loudness_detects_burst(mono_track_vod, tmp_path):
    wav = extract_audio(mono_track_vod, tmp_path / "a.wav")
    db = loudness(wav, hop=0.5)
    assert len(db) == 40
    assert db[21] - db[5] > 15


def test_extract_voice_stream(two_track_vod, tmp_path):
    wav = extract_audio(two_track_vod, tmp_path / "v.wav", stream=1)
    db = loudness(wav)
    assert db[10] - db[2] > 20


def test_normalize_speech_raises_quiet_passages(tmp_path):
    import numpy as np
    from scipy.io import wavfile
    from factory import media
    rate = 16000
    t = np.arange(rate * 60) / rate
    amp = np.where(t < 30, 0.5, 0.02)  # loud half, then a quiet half (-28 dB)
    src = tmp_path / "in.wav"
    wavfile.write(src, rate, (np.sin(2 * np.pi * 220 * t) * amp * 32767).astype(np.int16))
    out = media.normalize_speech(src, tmp_path / "out.wav")
    db_in, db_out = media.loudness(src, 10.0), media.loudness(out, 10.0)
    assert db_out[1] - db_out[5] < (db_in[1] - db_in[5]) - 10  # the loud/quiet gap shrank by more than 10 dB


def test_ffmpeg_failure_carries_stderr_tail(tmp_path):
    from factory.media import FfmpegError, ffmpeg
    with pytest.raises(FfmpegError) as exc:
        ffmpeg("-i", tmp_path / "absent.mp4", tmp_path / "out.mp4")
    assert "absent.mp4" in exc.value.stderr
    assert str(exc.value).startswith("ffmpeg failed: ")


def test_cli_prints_ffmpeg_error_without_traceback(monkeypatch, mono_track_vod, tmp_path, capsys):
    from factory import cli
    from factory.media import FfmpegError

    def boom(args, wd):
        raise FfmpegError("ffmpeg", "Invalid data")
    monkeypatch.setitem(cli.COMMANDS, "prepare", boom)
    assert cli.main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 1
    assert capsys.readouterr().err == "ffmpeg failed: Invalid data\n"
