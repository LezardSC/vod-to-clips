"""Which parts of the VOD are transcribed, and transcribing the parts a moment needs."""

import json

import pytest

from factory import coverage
from factory.paths import WorkDir


def _word(t: float, w: str) -> dict:
    return {"start": t, "end": t + 0.3, "word": w, "prob": 0.9}


def _seg(*words: dict) -> dict:
    return {"start": words[0]["start"], "end": words[-1]["end"], "text": "".join(w["word"] for w in words).strip(),
            "words": list(words)}


@pytest.fixture
def wd(tmp_path):
    """A work dir for a 3600 s VOD whose transcript is set by each test."""
    vod = tmp_path / "v.mp4"
    vod.write_bytes(b"x")
    w = WorkDir(vod, root=tmp_path / "work")
    w.info.write_text(json.dumps({"duration": 3600.0, "width": 1920, "height": 1080, "fps": 30.0, "audio_streams": 1}))
    return w


def _transcribed(wd: WorkDir, intervals, segments):
    wd.transcript.write_text(json.dumps({"model": "fake", "device": "cpu", "segments": segments}), encoding="utf-8")
    meta = {"source": "mix", "device": "cpu", "normalized": True, "language": "fr"}
    if intervals is not None:
        meta["intervals"] = [list(iv) for iv in intervals]
    wd.mark_done("transcribe", **meta)


class Fake:
    def __init__(self, segments=()):
        self.calls, self.segments = [], list(segments)

    def __call__(self, wav, start, end, language):
        self.calls.append((start, end, language))
        return self.segments


def _words(wd: WorkDir) -> list[tuple[float, str]]:
    data = json.loads(wd.transcript.read_text(encoding="utf-8"))
    return [(w["start"], w["word"]) for s in data["segments"] for w in s["words"]]


def test_normalize_merges_overlaps_and_touching_intervals():
    assert coverage.normalize([(10, 20), (0, 5), (19, 30), (30, 40)]) == [(0, 5), (10, 40)]


def test_a_small_hole_is_not_covered(wd):
    # 0.3 s between two transcribed parts: the words there were never transcribed
    _transcribed(wd, [(0, 100), (100.3, 150)], [])
    assert not coverage.is_covered(wd, 99, 101)
    assert coverage.missing(coverage.covered(wd), 99, 101) == [(100, 100.3)]


def test_missing_returns_the_gaps():
    assert coverage.missing([(0, 10), (20, 30)], 5, 25) == [(10, 20)]
    assert coverage.missing([], 5, 25) == [(5, 25)]
    assert coverage.missing([(0, 30)], 5, 25) == []


def test_covered_defaults_to_whole_vod_for_old_work_dirs(wd):
    assert coverage.covered(wd) == []
    _transcribed(wd, None, [])
    assert coverage.covered(wd) == [(0.0, 3600.0)]


def test_merge_piece_keeps_only_words_inside():
    new = [_seg(_word(98, " avant"), _word(101, " dedans"), _word(104, " après"))]
    merged = coverage.merge_piece([], new, 100, 103)
    assert merged == [{"start": 101, "end": 101.3, "text": "dedans", "words": [_word(101, " dedans")]}]


def test_cover_transcribes_only_the_gap(wd):
    _transcribed(wd, [(0, 100)], [_seg(_word(50, " a"))])
    fake = Fake([_seg(_word(120, " b"))])
    assert coverage.cover(wd, 50, 150, fake) == [(100, 150)]
    assert fake.calls == [(97.0, 153.0, "fr")]
    meta = wd.meta("transcribe")
    assert meta["intervals"] == [[0, 150]] and meta["language"] == "fr" and meta["device"] == "cpu"
    assert _words(wd) == [(50, " a"), (120, " b")]


def test_cover_does_not_double_words_at_the_seam(wd):
    _transcribed(wd, [(0, 100)], [_seg(_word(99.5, " seam"))])
    fake = Fake([_seg(_word(99.5, " seam"), _word(100.2, " next"))])
    coverage.cover(wd, 90, 130, fake)
    assert _words(wd) == [(99.5, " seam"), (100.2, " next")]


def test_cover_is_a_noop_when_covered(wd):
    _transcribed(wd, [(0, 200)], [])
    before = wd.transcript.stat().st_mtime_ns
    fake = Fake()
    assert coverage.cover(wd, 50, 150, fake) == []
    assert fake.calls == [] and wd.transcript.stat().st_mtime_ns == before


def test_cover_clamps_to_the_vod(wd):
    _transcribed(wd, [(0, 3500)], [])
    fake = Fake()
    assert coverage.cover(wd, 3550, 4000, fake) == [(3550, 3600)]
    assert fake.calls == [(3547.0, 3600.0, "fr")]


def test_is_covered(wd):
    _transcribed(wd, [(0, 100), (200, 300)], [])
    assert coverage.is_covered(wd, 10, 90)
    assert not coverage.is_covered(wd, 90, 210)


def test_cover_does_nothing_before_prepare_transcribed(wd):
    fake = Fake()
    assert coverage.cover(wd, 0, 100, fake) == [] and fake.calls == []


def test_cover_drops_a_word_the_old_pass_already_has(wd):
    # the first pass heard "salut" at 600.02; the new piece hears it at 599.95, just before the seam
    _transcribed(wd, [(600, 3600)], [_seg(_word(600.02, " salut"), _word(600.5, " toi"))])
    fake = Fake([_seg(_word(599.0, " hey"), {"start": 599.95, "end": 600.35, "word": " salut", "prob": 0.9})])
    coverage.cover(wd, 500, 700, transcriber=fake)
    assert [w for _, w in _words(wd)] == [" hey", " salut", " toi"]


def test_recipe_span_outside_the_transcribed_part_is_refused(wd):
    from factory.checks import recipe_problems
    from factory.schemas import Recipe
    _transcribed(wd, [(600, 3600)], [])
    recipe = Recipe.model_validate({"moment_id": 1, "spans": [{"start": 300, "end": 310}, {"start": 700, "end": 720}],
                                    "hook": "h", "post_title": "t", "post_description": "d"})
    problems = recipe_problems(wd, recipe)
    assert any("factory cover" in p and "300" in p for p in problems), problems
    assert not any("700" in p for p in problems)
