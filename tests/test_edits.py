import json

import pytest

from factory.config import MAX_CLIP_SECONDS
from factory.edits import EditError, apply_edit
from factory.subtitles import clip_words, subtitle_cues
from factory.schemas import ClipEditRequest, Span, SubtitleEdits, TextEdit, TrimEdit, WordEdit, WordsEdit

from conftest import moment_dict
from test_render import wd, write_recipe  # noqa: F401  (fixture)


def recipe(wd):
    return json.loads(wd.recipe(1).read_text())


def moment(wd):
    return json.loads(wd.moments.read_text())["moments"][0]


def subs(wd):
    return json.loads(wd.subs(1).read_text())


def word(at, action, text=None):
    return WordEdit(op="word", at=at, action=action, text=text)


def set_moment(wd, **kw):
    ml = json.loads(wd.moments.read_text())
    ml["moments"][0].update(kw)
    wd.moments.write_text(json.dumps(ml))


def test_edit_request_parses_by_op():
    assert isinstance(ClipEditRequest.model_validate({"edit": {"op": "trim", "end": 1}}).edit, TrimEdit)
    assert isinstance(ClipEditRequest.model_validate({"edit": {"op": "text", "field": "hook", "text": "x"}}).edit, TextEdit)


def test_trim_end_later(wd):
    write_recipe(wd)
    assert apply_edit(wd, 1, TrimEdit(op="trim", end=0.5)) == "render"
    assert recipe(wd)["spans"][-1]["end"] == 9.5
    assert moment(wd)["end"] == 9.5


def test_trim_start_later_shortens(wd):
    write_recipe(wd)
    apply_edit(wd, 1, TrimEdit(op="trim", start=0.5))
    assert recipe(wd)["spans"][0]["start"] == 1.5
    assert moment(wd)["start"] == 1.5


def test_trim_clamped_at_zero(wd):
    write_recipe(wd)
    apply_edit(wd, 1, TrimEdit(op="trim", start=-5))
    assert recipe(wd)["spans"][0]["start"] == 0.0


def test_trim_refused_leaves_files_untouched(wd):
    write_recipe(wd, spans=[{"start": 1, "end": 4}, {"start": 6, "end": 9}])
    wd.subs(1).write_text(json.dumps({"moment_id": 1, "censor": [3.5]}))
    files = [wd.recipe(1), wd.moments, wd.subs(1)]
    before = [f.read_bytes() for f in files]
    with pytest.raises(EditError):
        apply_edit(wd, 1, TrimEdit(op="trim", start=3.0))
    assert [f.read_bytes() for f in files] == before


def test_trim_too_long_refused(wd, monkeypatch):
    write_recipe(wd, spans=[{"start": 1, "end": 9}])
    monkeypatch.setattr("factory.schemas.MAX_CLIP_SECONDS", 8.2)
    before = [wd.recipe(1).read_bytes(), wd.moments.read_bytes()]
    with pytest.raises(EditError):
        apply_edit(wd, 1, TrimEdit(op="trim", end=0.5))
    assert [wd.recipe(1).read_bytes(), wd.moments.read_bytes()] == before
    assert MAX_CLIP_SECONDS > 8.2


def test_trim_adjusts_speakers(wd):
    write_recipe(wd)
    spk = [{"start": 1, "end": 5, "speaker": "streamer"}, {"start": 5, "end": 9, "speaker": "content"}]
    set_moment(wd, start=1.0, end=9.0, speakers=spk)
    apply_edit(wd, 1, TrimEdit(op="trim", end=-2))
    assert [(s["start"], s["end"]) for s in moment(wd)["speakers"]] == [(1, 5), (5, 9)]  # kept: shrinking is reversible
    apply_edit(wd, 1, TrimEdit(op="trim", end=3))
    assert moment(wd)["speakers"][-1]["end"] == 10


def test_trim_there_and_back_keeps_the_speaker_labels(wd):
    write_recipe(wd)
    spk = [{"start": 1, "end": 5, "speaker": "streamer"}, {"start": 5, "end": 9, "speaker": "content"}]
    set_moment(wd, start=1.0, end=9.0, speakers=spk)
    apply_edit(wd, 1, TrimEdit(op="trim", end=-5))
    apply_edit(wd, 1, TrimEdit(op="trim", end=5))
    assert moment(wd)["speakers"] == spk


def test_trim_longer_extends_the_last_speaker_span(wd):
    write_recipe(wd)
    set_moment(wd, start=1.0, end=9.0, speakers=[{"start": 1, "end": 9, "speaker": "content"}])
    apply_edit(wd, 1, TrimEdit(op="trim", start=-0.5, end=0.5))
    assert moment(wd)["speakers"] == [{"start": 0.5, "end": 9.5, "speaker": "content"}]


def test_trim_prunes_subtitle_edits(wd):
    write_recipe(wd)
    wd.subs(1).write_text(json.dumps({"moment_id": 1, "fixes": [{"at": 3.5, "text": "monde"}]}))
    apply_edit(wd, 1, TrimEdit(op="trim", end=-5.8))
    assert subs(wd)["fixes"] == []


def test_fix_word_marks_streamer(wd):
    write_recipe(wd)
    assert apply_edit(wd, 1, word(2.5, "fix", "pain")) == "render"
    assert subs(wd)["fixes"] == [{"at": 2.5, "text": "pain"}]
    assert subs(wd)["streamer"] == [2.5]


def test_fix_replaces_existing_fix(wd):
    write_recipe(wd)
    apply_edit(wd, 1, word(2.5, "fix", "pain"))
    apply_edit(wd, 1, word(2.5, "fix", "vin"))
    assert subs(wd)["fixes"] == [{"at": 2.5, "text": "vin"}]
    assert subs(wd)["streamer"] == [2.5]


def merged(wd, first=" j", second="'ai"):
    wd.transcript.write_text(json.dumps({"model": "fake", "device": "cpu", "segments": [
        {"start": 2.0, "end": 3.0, "text": "j'ai", "words": [
            {"start": 2.0, "end": 2.1, "word": first, "prob": 0.9},
            {"start": 2.2, "end": 2.4, "word": second, "prob": 0.9}]}]}))
    write_recipe(wd)


def test_fix_on_merged_cue_drops_the_rest(wd):
    merged(wd)
    apply_edit(wd, 1, word(2.0, "fix", "j'avais"))
    assert subs(wd)["fixes"] == [{"at": 2.0, "text": "j'avais"}]
    assert subs(wd)["drop"] == [2.2]
    assert subs(wd)["streamer"] == [2.0, 2.2]


def test_censor_and_uncensor(wd):
    write_recipe(wd)
    apply_edit(wd, 1, word(2.5, "censor"))
    assert subs(wd)["censor"] == [2.5]
    apply_edit(wd, 1, word(2.5, "uncensor"))
    assert subs(wd)["censor"] == [] and subs(wd)["streamer"] == [2.5]


def test_censor_merged_cue_uses_a_fix_and_uncensor_removes_it(wd):
    merged(wd, " aujourd", "'hui")
    apply_edit(wd, 1, word(2.0, "censor"))
    assert subs(wd)["fixes"] == [{"at": 2.0, "text": "a******'h**"}] and subs(wd)["drop"] == [2.2]
    apply_edit(wd, 1, word(2.0, "uncensor"))
    assert subs(wd)["fixes"] == [] and subs(wd)["drop"] == []


def test_uncensor_auto_refused(wd):
    write_recipe(wd)
    wd.transcript.write_text(json.dumps({"model": "fake", "device": "cpu", "segments": [
        {"start": 2.0, "end": 3.0, "text": "merde", "words": [{"start": 2.0, "end": 2.4, "word": " merde", "prob": 0.9}]}]}))
    with pytest.raises(EditError):
        apply_edit(wd, 1, word(2.0, "uncensor"))
    assert not wd.subs(1).exists()


def test_drop_then_reset_keeps_streamer_mark(wd):
    write_recipe(wd)
    apply_edit(wd, 1, word(2.5, "drop"))
    assert subs(wd)["drop"] == [2.5]
    apply_edit(wd, 1, word(2.5, "reset"))
    assert subs(wd)["drop"] == [] and subs(wd)["streamer"] == [2.5]


def test_add_after_and_before(wd):
    write_recipe(wd)
    apply_edit(wd, 1, word(2.5, "add_after", "genre"))
    apply_edit(wd, 1, word(2.0, "add_before", "eh"))
    assert subs(wd)["fixes"] == [{"at": 2.5, "text": "tout genre"}, {"at": 2.0, "text": "eh salut"}]


def test_unknown_word_refused(wd):
    write_recipe(wd)
    with pytest.raises(EditError):
        apply_edit(wd, 1, word(99, "drop"))


def test_fix_without_text_refused(wd):
    write_recipe(wd)
    with pytest.raises(EditError):
        apply_edit(wd, 1, word(2.5, "fix"))
    assert not wd.subs(1).exists()


def test_hook_text_waives_when_hook_pref_off(wd):
    write_recipe(wd)
    wd.preferences.write_text(json.dumps({"editing": {"hook": False}}))
    assert apply_edit(wd, 1, TextEdit(op="text", field="hook", text="Nouveau hook")) == "render"
    assert recipe(wd)["hook"] == "Nouveau hook" and recipe(wd)["waived"] == ["hook"]


def test_hook_text_does_not_waive_when_hook_pref_on(wd):
    write_recipe(wd)
    apply_edit(wd, 1, TextEdit(op="text", field="hook", text="Nouveau hook"))
    assert recipe(wd)["waived"] == []


def test_title_returns_retitle(wd):
    write_recipe(wd)
    assert apply_edit(wd, 1, TextEdit(op="text", field="post_title", text="Autre")) == "retitle"
    assert recipe(wd)["post_title"] == "Autre"


def test_unchanged_text_returns_none(wd):
    write_recipe(wd)
    assert apply_edit(wd, 1, TextEdit(op="text", field="post_title", text="Le titre test")) == "none"


def test_reset_fixed_merged_cue_restores_swallowed_words(wd):
    merged(wd)
    apply_edit(wd, 1, word(2.0, "fix", "j'avais"))
    apply_edit(wd, 1, word(2.0, "reset"))
    assert subs(wd)["fixes"] == [] and subs(wd)["drop"] == []
    assert subs(wd)["streamer"] == [2.0, 2.2]


def test_trim_unchanged_after_clamp_returns_none(wd):
    write_recipe(wd, spans=[{"start": 0.0, "end": 9.0}])
    files = [wd.recipe(1), wd.moments]
    before = [f.read_bytes() for f in files]
    assert apply_edit(wd, 1, TrimEdit(op="trim", start=-5)) == "none"
    assert [f.read_bytes() for f in files] == before


def test_reset_fixed_cue_leaves_a_separately_dropped_neighbour(wd):
    write_recipe(wd)
    apply_edit(wd, 1, word(2.0, "fix", "pain"))
    apply_edit(wd, 1, word(2.5, "drop"))
    apply_edit(wd, 1, word(2.0, "reset"))
    assert subs(wd)["fixes"] == [] and subs(wd)["drop"] == [2.5]


def test_trim_past_hand_fixed_word_keeps_word_edits_working(wd):
    write_recipe(wd)
    apply_edit(wd, 1, word(2.0, "fix", "salue"))
    apply_edit(wd, 1, TrimEdit(op="trim", start=1.3))
    assert subs(wd)["fixes"] == [] and 2.0 not in subs(wd)["streamer"]
    assert apply_edit(wd, 1, word(2.5, "fix", "tous")) == "render"


def test_trim_both_edges_is_one_edit(wd):
    write_recipe(wd)
    assert apply_edit(wd, 1, TrimEdit(op="trim", start=0.5, end=0.5)) == "render"
    span = recipe(wd)["spans"][0]
    assert (span["start"], span["end"]) == (1.5, 9.5)
    assert (moment(wd)["start"], moment(wd)["end"]) == (1.5, 9.5)


def test_trim_both_edges_refused_as_a_whole(wd):
    write_recipe(wd)
    before = wd.recipe(1).read_bytes()
    with pytest.raises(EditError):
        apply_edit(wd, 1, TrimEdit(op="trim", start=4, end=-4))
    assert wd.recipe(1).read_bytes() == before


def test_trim_with_a_passage_outside_the_moment_is_not_refused(wd, monkeypatch):
    write_recipe(wd, spans=[{"start": 1, "end": 5}, {"start": 12, "end": 15}])
    set_moment(wd, start=1.0, end=5.0)
    monkeypatch.setattr("factory.edits.MAX_MOMENT_SECONDS", 6)  # (first span's start, last span's end) would not fit
    assert apply_edit(wd, 1, TrimEdit(op="trim", start=0.5)) == "render"
    assert (moment(wd)["start"], moment(wd)["end"]) == (1.5, 5.0)  # the last span is outside: its window edge stays
    assert apply_edit(wd, 1, TrimEdit(op="trim", end=0.5)) == "render"
    assert recipe(wd)["spans"][-1]["end"] == 15.5
    assert (moment(wd)["start"], moment(wd)["end"]) == (1.5, 5.0)


def test_trim_one_edge_leaves_the_moments_other_edge(wd):
    write_recipe(wd, spans=[{"start": 2, "end": 7}])
    set_moment(wd, start=1.0, end=9.0, speakers=[{"start": 1, "end": 2, "speaker": "content"}])
    apply_edit(wd, 1, TrimEdit(op="trim", end=0.5))
    assert (moment(wd)["start"], moment(wd)["end"]) == (1.0, 7.5)
    assert moment(wd)["speakers"] == [{"start": 1, "end": 2, "speaker": "content"}]


def test_trim_moves_the_layout_stamp_with_the_window(wd):
    write_recipe(wd)
    set_moment(wd, start=1.0, end=9.0)
    wd.layout_src(1).write_text(json.dumps({"start": 1.0, "end": 9.0}))
    apply_edit(wd, 1, TrimEdit(op="trim", end=0.5))
    assert json.loads(wd.layout_src(1).read_text()) == {"start": 1.0, "end": 9.5}


def test_trim_leaves_a_layout_stamp_of_another_window(wd):
    write_recipe(wd)
    set_moment(wd, start=1.0, end=9.0)
    wd.layout_src(1).write_text(json.dumps({"start": 50.0, "end": 60.0}))  # already stale: must still be re-detected
    apply_edit(wd, 1, TrimEdit(op="trim", end=0.5))
    assert json.loads(wd.layout_src(1).read_text()) == {"start": 50.0, "end": 60.0}


def test_trim_too_long_for_the_moment_is_refused_in_french(wd, monkeypatch):
    monkeypatch.setenv("FACTORY_LANG", "fr")
    write_recipe(wd, spans=[{"start": 1, "end": 9}])
    set_moment(wd, start=1.0, end=9.0)
    monkeypatch.setattr("factory.edits.MAX_MOMENT_SECONDS", 8.2)
    with pytest.raises(EditError, match="trop long"):
        apply_edit(wd, 1, TrimEdit(op="trim", end=0.5))


def shown_cues(wd):
    return subtitle_cues(clip_words(wd, [Span(start=1, end=9)]), SubtitleEdits(**subs(wd)), language="en")


def close_tokens(wd):
    """Two tokens of one word, closer than the matching tolerance."""
    wd.transcript.write_text(json.dumps({"model": "fake", "device": "cpu", "segments": [
        {"start": 2.0, "end": 3.0, "text": "j'ai", "words": [
            {"start": 2.0, "end": 2.02, "word": " j", "prob": 0.9},
            {"start": 2.02, "end": 2.4, "word": "'ai", "prob": 0.9}]}]}))
    write_recipe(wd)


def test_fix_on_tokens_closer_than_the_tolerance_shows_the_fix(wd):
    close_tokens(wd)
    apply_edit(wd, 1, word(2.0, "fix", "j'avais"))
    assert "j'avais" in [c.text for c in shown_cues(wd) if c.state != "dropped"]


def test_drop_on_tokens_closer_than_the_tolerance_removes_both(wd):
    close_tokens(wd)
    apply_edit(wd, 1, word(2.0, "drop"))
    assert sorted(subs(wd)["drop"]) == [2.0, 2.02]
    assert [c.state for c in shown_cues(wd)] == ["dropped", "dropped"]


def test_censor_elided_word_stars_it(wd):
    wd.transcript.write_text(json.dumps({"model": "fake", "device": "cpu", "segments": [
        {"start": 2.0, "end": 3.0, "text": "l'idiot", "words": [
            {"start": 2.0, "end": 2.1, "word": " l'", "prob": 0.9},
            {"start": 2.2, "end": 2.4, "word": "idiot", "prob": 0.9}]}]}))
    write_recipe(wd)
    apply_edit(wd, 1, word(2.0, "censor"))
    assert subs(wd)["fixes"] == [{"at": 2.0, "text": "l'i****"}]


def test_set_content_voice_then_back_then_reset(wd):
    write_recipe(wd)
    assert apply_edit(wd, 1, word(2.5, "set_content")) == "render"
    assert subs(wd)["voice"] == [{"at": 2.5, "voice": "content"}]
    assert subs(wd)["streamer"] == [2.5]
    apply_edit(wd, 1, word(2.5, "set_streamer"))
    assert subs(wd)["voice"] == [{"at": 2.5, "voice": "streamer"}]
    apply_edit(wd, 1, word(2.5, "set_content"))
    apply_edit(wd, 1, word(2.5, "fix", "pain"))  # a fix keeps the voice
    assert subs(wd)["voice"] == [{"at": 2.5, "voice": "content"}]
    apply_edit(wd, 1, word(2.5, "reset"))
    assert subs(wd)["voice"] == []


def test_set_voice_refused_on_a_dropped_word_and_with_a_mic_track(wd):
    write_recipe(wd)
    apply_edit(wd, 1, word(2.5, "drop"))
    with pytest.raises(EditError):
        apply_edit(wd, 1, word(2.5, "set_content"))
    apply_edit(wd, 1, word(2.5, "reset"))
    wd.mark_done("transcribe", source="voice")
    with pytest.raises(EditError):
        apply_edit(wd, 1, word(2.5, "set_content"))


def test_words_edit_applies_every_edit_in_order_in_one_write(wd):
    write_recipe(wd)
    assert apply_edit(wd, 1, WordsEdit(op="words", edits=[word(2.5, "fix", "pain"), word(2.5, "fix", "vin")])) == "render"
    assert subs(wd)["fixes"] == [{"at": 2.5, "text": "vin"}]
    assert subs(wd)["streamer"] == [2.5]


def test_words_edit_parses_by_op_and_needs_an_edit():
    batch = {"op": "words", "edits": [{"op": "word", "at": 2.5, "action": "drop"}]}
    assert isinstance(ClipEditRequest.model_validate({"edit": batch}).edit, WordsEdit)
    with pytest.raises(ValueError):
        ClipEditRequest.model_validate({"edit": {"op": "words", "edits": []}})


def test_words_edit_refused_as_a_whole_leaves_the_subs_untouched(wd):
    write_recipe(wd)
    apply_edit(wd, 1, word(2.5, "fix", "pain"))
    before = wd.subs(1).read_text()
    with pytest.raises(EditError):
        apply_edit(wd, 1, WordsEdit(op="words", edits=[word(2.5, "fix", "vin"), word(99.0, "drop")]))
    assert wd.subs(1).read_text() == before
