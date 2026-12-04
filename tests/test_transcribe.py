import json
import sys
import types

import pytest

from conftest import FIXTURES
from factory import transcribe as tr
from factory import transcript


@pytest.mark.slow
def test_transcribe_french_tts(tmp_path):
    out = tmp_path / "t.json"
    device = tr.transcribe(FIXTURES / "fr_speech.wav", out, model="small")
    assert device in ("cpu", "cuda")
    data = json.loads(out.read_text(encoding="utf-8"))
    text = " ".join(w["word"].strip().lower() for s in data["segments"] for w in s["words"])
    assert "bonjour" in text
    assert all(w["end"] >= w["start"] for s in data["segments"] for w in s["words"])
    assert data["model"] == "small"
    segs = transcript.load(out)
    assert segs and segs[0].words and isinstance(segs[0].words[0], transcript.Word)


def test_pick_device_falls_back_to_cpu(monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("Library libcublas.so.12 is not found")

    monkeypatch.setattr(tr, "_cuda_works", broken)
    assert tr.pick_device() == ("cpu", "int8")


def test_pick_device_fallback_message_follows_the_language(monkeypatch, capsys):
    def broken(*a, **k):
        raise RuntimeError("no cuda")

    monkeypatch.setattr(tr, "_cuda_works", broken)
    monkeypatch.delenv("FACTORY_LANG", raising=False)
    tr.pick_device()
    assert "GPU unavailable" in capsys.readouterr().err
    monkeypatch.setenv("FACTORY_LANG", "fr")
    tr.pick_device()
    assert "GPU indisponible" in capsys.readouterr().err


def test_merge_window_replaces_only_segments_starting_inside():
    from factory.transcribe import merge_window
    seg = lambda t: {"start": t, "end": t + 1, "text": str(t), "words": []}  # noqa: E731
    out = merge_window([seg(1), seg(5), seg(9)], [seg(4.5), seg(6), seg(12)], 4, 8)
    assert [s["start"] for s in out] == [1, 4.5, 6, 9]


@pytest.mark.parametrize("windows", [False, True])
def test_preload_cuda_libs_silent_without_nvidia(monkeypatch, windows):
    import builtins
    import os

    from factory import config

    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name == "nvidia" or name.startswith("nvidia."):
            raise ImportError(name)
        return real_import(name, *a, **k)

    monkeypatch.setattr(config, "IS_WINDOWS", windows)
    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.setenv("PATH", "/sentinel")
    tr._preload_cuda_libs()
    assert os.environ["PATH"] == "/sentinel"


@pytest.mark.parametrize("windows", [True, False])
def test_preload_cuda_libs_dll_directories(monkeypatch, tmp_path, windows):
    import os
    import sys
    import types

    from factory import config

    (tmp_path / "cublas/bin").mkdir(parents=True)
    (tmp_path / "cudnn/bin").mkdir(parents=True)
    fake = types.ModuleType("nvidia")
    fake.__path__ = [str(tmp_path)]
    added, loaded = [], []
    monkeypatch.setitem(sys.modules, "nvidia", fake)
    monkeypatch.setattr(config, "IS_WINDOWS", windows)
    monkeypatch.setattr(os, "add_dll_directory", added.append, raising=False)
    monkeypatch.setattr(tr.ctypes, "CDLL", lambda *a, **k: loaded.append(a))
    sentinel = os.pathsep.join(["/sentinel/a", "/sentinel/b"])
    monkeypatch.setenv("PATH", sentinel)
    dirs = [str(tmp_path / "cublas/bin"), str(tmp_path / "cudnn/bin")]
    tr._preload_cuda_libs()
    assert loaded == []
    assert added == (dirs if windows else [])
    if windows:
        assert os.environ["PATH"] == os.pathsep.join(dirs + ["/sentinel/a", "/sentinel/b"])
        tr._preload_cuda_libs()  # once per model build: PATH must not grow
        assert os.environ["PATH"] == os.pathsep.join(dirs + ["/sentinel/a", "/sentinel/b"])
    else:
        assert os.environ["PATH"] == sentinel


def test_preload_cuda_libs_path_dedup_ignores_case_and_trailing_separator(monkeypatch, tmp_path):
    import os
    import types

    from factory import config

    (tmp_path / "cublas/bin").mkdir(parents=True)
    (tmp_path / "cudnn/bin").mkdir(parents=True)
    fake = types.ModuleType("nvidia")
    fake.__path__ = [str(tmp_path)]
    monkeypatch.setitem(sys.modules, "nvidia", fake)
    monkeypatch.setattr(config, "IS_WINDOWS", True)
    monkeypatch.setattr(os, "add_dll_directory", lambda d: None, raising=False)
    existing = str(tmp_path / "CUBLAS/bin").replace("\\", "/") + os.sep
    monkeypatch.setenv("PATH", os.pathsep.join(["/x", existing]))
    tr._preload_cuda_libs()
    parts = os.environ["PATH"].split(os.pathsep)
    assert parts == [str(tmp_path / "cudnn/bin"), "/x", existing]


def test_ensure_av_keeps_real_av_when_import_works(capsys):
    import av

    tr._ensure_av()
    assert sys.modules["av"] is av
    assert capsys.readouterr().err == ""


def test_ensure_av_installs_stub_when_import_blocked(monkeypatch, capsys):
    real_import = tr.importlib.import_module

    def blocked(name, *a, **k):
        if name == "av":
            raise ImportError("DLL load failed while importing graph: blocked")
        return real_import(name, *a, **k)

    monkeypatch.setattr(tr.importlib, "import_module", blocked)
    # monkeypatch restores (or removes) these entries after the test, so the stub never leaks.
    monkeypatch.setitem(sys.modules, "av", types.ModuleType("av"))
    monkeypatch.setitem(sys.modules, "av.filter", types.ModuleType("av.filter"))
    monkeypatch.setitem(sys.modules, "avalanche", types.ModuleType("avalanche"))
    stale = sys.modules["av.filter"]

    tr._ensure_av()

    stub = sys.modules["av"]
    assert isinstance(stub, types.ModuleType)
    assert "av.filter" not in sys.modules and sys.modules.get("av.filter") is not stale
    assert "avalanche" in sys.modules
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1 and "PyAV unavailable" in err
    with pytest.raises((ImportError, RuntimeError)):
        stub.open
    monkeypatch.delitem(sys.modules, "avalanche")


def test_whisper_model_calls_ensure_av_before_importing_faster_whisper(monkeypatch):
    import faster_whisper

    calls = []
    monkeypatch.setattr(tr, "_ensure_av", lambda: calls.append("av"))
    monkeypatch.setattr(tr, "_preload_cuda_libs", lambda: calls.append("cuda"))
    monkeypatch.setattr(faster_whisper, "WhisperModel", lambda *a, **k: calls.append("model") or "m")
    assert tr._whisper_model("tiny") == "m"
    assert "av" in calls and calls.index("av") < calls.index("model")


class _FakeModel:
    """Stands in for faster-whisper: one segment with one word, 1 s into whatever audio it is given."""

    def __init__(self):
        self.lengths, self.kwargs = [], []

    def transcribe(self, audio, **kwargs):
        from types import SimpleNamespace as NS
        self.lengths.append(len(audio))
        self.kwargs.append(kwargs)
        word = NS(start=1.0, end=1.5, word=" mot", probability=0.9)
        return iter([NS(start=1.0, end=1.5, text=" mot", words=[word])]), None


def _wav(path, seconds):
    import numpy as np
    from scipy.io import wavfile
    wavfile.write(path, 16000, np.zeros(int(seconds * 16000), dtype=np.int16))
    return path


@pytest.fixture
def fake_model(monkeypatch):
    model = _FakeModel()
    monkeypatch.setattr(tr, "_whisper_model", lambda *a, **k: model)
    monkeypatch.setattr(tr, "pick_device", lambda: ("cpu", "int8"))
    return model


def test_transcribe_range_slices_and_shifts(tmp_path, fake_model):
    out = tmp_path / "t.json"
    tr.transcribe(_wav(tmp_path / "a.wav", 10), out, language="fr", start=4.0, end=7.0)
    # 3 s of margin before, and after up to the end of the file: 1.0 → 10.0
    assert fake_model.lengths == [9 * 16000]
    # the fake word comes 1 s into the decoded audio, at 2.0: before the part asked for, so it is not kept
    assert json.loads(out.read_text(encoding="utf-8"))["segments"] == []


def test_transcribe_window_decodes_like_the_main_pass(tmp_path, fake_model):
    wav = _wav(tmp_path / "a.wav", 10)
    segs = tr.transcribe_window(wav, 2.0, 6.0, "fr")
    assert fake_model.lengths == [4 * 16000]
    assert segs[0]["start"] == 3.0 and segs[0]["words"][0]["start"] == 3.0
    tr.transcribe(wav, tmp_path / "t.json", language="fr")
    assert fake_model.kwargs[0] == fake_model.kwargs[1]
