"""The main pass on part of the VOD hears the edges whole and keeps only the words that start inside."""

import json

from factory import transcribe


def _w(t: float, word: str) -> dict:
    return {"start": t, "end": t + 0.4, "word": word, "prob": 0.9}


def test_ranged_pass_decodes_a_margin_and_keeps_the_words_inside(tmp_path, monkeypatch):
    seen = []

    def decode(wav, start, end, model, language):
        seen.append((start, end))
        words = [_w(6.0, " avant"), _w(9.9, " bord"), _w(10.1, " dedans"), _w(19.9, " fin"), _w(20.5, " après")]
        return "cpu", iter([{"start": 6.0, "end": 20.9, "text": "x", "words": words}])

    monkeypatch.setattr(transcribe, "_decode", decode)
    out = tmp_path / "t.json"
    transcribe.transcribe(tmp_path / "a.wav", out, start=10.0, end=20.0)
    assert seen == [(7.0, 23.0)]
    segs = json.loads(out.read_text(encoding="utf-8"))["segments"]
    assert [w["word"] for s in segs for w in s["words"]] == [" dedans", " fin"]
    assert segs[0]["start"] == 10.1 and segs[0]["text"] == "dedans fin"


def test_whole_pass_is_unchanged(tmp_path, monkeypatch):
    seen = []

    def decode(wav, start, end, model, language):
        seen.append((start, end))
        return "cpu", iter([{"start": 0.5, "end": 0.9, "text": "a", "words": [_w(0.5, " a")]}])

    monkeypatch.setattr(transcribe, "_decode", decode)
    out = tmp_path / "t.json"
    transcribe.transcribe(tmp_path / "a.wav", out)
    assert seen == [(0.0, None)]
    assert json.loads(out.read_text(encoding="utf-8"))["segments"][0]["text"] == "a"
