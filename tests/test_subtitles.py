import re
import pytest

from factory import config
from factory.schemas import Span, SpeakerSpan, SubFix, SubtitleEdits
from factory.subtitles import (_ass_color, _sensitive, apply_edits, censor_word, glue_elisions, shown_words,
                              subtitle_cues, write_ass)
from factory.transcript import Word


def build_ass(words, speakers, spans, out, edits=None, *, language):
    """The subtitles of a clip made of `spans`, from every transcript word (render does the same via clip_words)."""
    return write_ass(shown_words(words, spans), spans, out, edits, speakers, language=language)


def words_at(times):
    return [Word(t, t + 0.4, f" w{t}", 0.9) for t in times]


def test_ass_subtitles_content_speech_with_its_own_highlight(tmp_path):
    speakers = [SpeakerSpan(start=0, end=5, speaker="streamer"), SpeakerSpan(start=5, end=10, speaker="content")]
    ass = build_ass(words_at([1, 2, 6, 7]), speakers, [Span(start=0, end=10)], tmp_path / "s.ass", language="fr").read_text(encoding="utf-8")
    lines = {w: next(line for line in ass.splitlines() if "w%d" % w in line) for w in (1, 6)}
    assert config.SUB_HIGHLIGHT_CONTENT != config.SUB_HIGHLIGHT
    assert _ass_color(config.SUB_HIGHLIGHT) in lines[1] and _ass_color(config.SUB_HIGHLIGHT_CONTENT) not in lines[1]
    assert _ass_color(config.SUB_HIGHLIGHT_CONTENT) in lines[6] and _ass_color(config.SUB_HIGHLIGHT) not in lines[6]
    assert "PlayResY: 1920" in ass and f"\\pos({config.SUB_POS[0]},{config.SUB_POS[1]})" in ass


def test_ass_all_words_without_labels(tmp_path):
    ass = build_ass(words_at([1, 6]), [], [Span(start=0, end=10)], tmp_path / "s.ass", language="fr").read_text(encoding="utf-8")
    assert "w1" in ass and "w6" in ass


def test_ass_highlights_current_word_and_maps_cut_time(tmp_path):
    spans = [Span(start=0, end=3), Span(start=10, end=13)]
    ass = build_ass(words_at([1, 5, 11]), [], spans, tmp_path / "s.ass", language="fr").read_text(encoding="utf-8")
    assert "w5" not in ass                    # inside the cut
    assert "0:00:04.00" in ass                # word at 11 s lands at 4 s in the output
    assert "&H0000E0FF&" in ass               # #FFE000 in ASS BGR


def test_ass_lines_are_short(tmp_path):
    ws = [Word(i * 0.3, i * 0.3 + 0.25, f" mot{i}", 0.9) for i in range(10)]
    ass = build_ass(ws, [], [Span(start=0, end=5)], tmp_path / "s.ass", language="fr").read_text(encoding="utf-8")
    events = [line for line in ass.splitlines() if line.startswith("Dialogue:")]
    assert len(events) == 10
    for e in events:
        text = e.split(",", 9)[9]
        plain = "".join(part.split("}")[-1] for part in text.split("{"))
        assert len(plain.split()) <= 3


def test_subtitle_line_middle_sits_at_60_percent_from_the_bottom():
    # SUB_POS anchors the bottom of the line; the owner wants its middle at 60 % of the height.
    middle = config.SUB_POS[1] - config.SUB_SIZE / 2
    assert abs((config.OUT_H - middle) / config.OUT_H - 0.60) < 0.01


def test_censor_word_keeps_first_letter_and_punctuation():
    assert censor_word(" violer,") == " v*****,"
    assert censor_word("Viol") == "V***"


def test_sensitive_words_are_censored_automatically(tmp_path):
    ws = [Word(1, 1.4, " violer", 0.9), Word(1.5, 1.9, " violet", 0.9), Word(2, 2.4, " violon", 0.9)]
    ass = build_ass(ws, [], [Span(start=0, end=5)], tmp_path / "s.ass", language="fr").read_text(encoding="utf-8")
    assert "violer" not in ass and "v*****" in ass
    assert "violet" in ass and "violon" in ass


def test_censor_word_stars_an_elided_word():
    assert censor_word(" l'enculé") == " l'e*****"
    assert censor_word(" aujourd'hui,") == " a******'h**,"


def test_edit_points_at_the_nearest_word_within_the_tolerance():
    words = [Word(10.0, 10.02, " j", 1.0), Word(10.02, 10.3, "'ai", 1.0)]
    edits = SubtitleEdits(moment_id=1, fixes=[SubFix(at=10.0, text="j'avais")], drop=[10.02])
    assert [w.word.strip() for w in apply_edits(words, edits, language="fr")] == ["j'avais"]


def test_edits_fix_and_censor_words(tmp_path):
    edits = SubtitleEdits(moment_id=1, fixes=[SubFix(at=2, text="bonjour")], censor=[3])
    ws = apply_edits(words_at([1, 2, 3]), edits, language="fr")
    assert [w.word.strip() for w in ws] == ["w1", "bonjour", "w*"]
    ass = build_ass(words_at([1, 2, 3]), [], [Span(start=0, end=5)], tmp_path / "s.ass", edits, language="fr").read_text(encoding="utf-8")
    assert "bonjour" in ass and "w2" not in ass and " w3" not in ass


def test_edit_matching_no_word_is_an_error(monkeypatch):
    with pytest.raises(ValueError, match="^no word starts at 7.00"):
        apply_edits(words_at([1, 2]), SubtitleEdits(moment_id=1, fixes=[SubFix(at=7, text="x")]), language="fr")
    monkeypatch.setenv("FACTORY_LANG", "fr")  # wrapped in a French sentence by render/check: no English inside
    with pytest.raises(ValueError, match="^aucun mot ne commence à 7.00"):
        apply_edits(words_at([1, 2]), SubtitleEdits(moment_id=1, fixes=[SubFix(at=7, text="x")]), language="fr")


def test_shown_words_are_all_words_inside_spans():
    ws = shown_words(words_at([1, 4, 6, 12]), [Span(start=0, end=3), Span(start=4.5, end=20)])
    assert [w.start for w in ws] == [1, 6, 12]


def test_a_line_never_mixes_the_two_voices(tmp_path):
    speakers = [SpeakerSpan(start=0, end=2.5, speaker="content")]
    ass = build_ass(words_at([1, 2, 3]), speakers, [Span(start=0, end=10)], tmp_path / "s.ass", language="fr").read_text(encoding="utf-8")
    assert not any("w2" in line and "w3" in line for line in ass.splitlines())


def test_edits_can_drop_a_word_merged_into_the_previous_fix():
    edits = SubtitleEdits(moment_id=1, fixes=[SubFix(at=1, text="scoubidou")], drop=[2])
    assert [w.word.strip() for w in apply_edits(words_at([1, 2, 3]), edits, language="fr")] == ["scoubidou", "w3"]


def test_fix_stays_on_screen_over_dropped_word():
    edits = SubtitleEdits(moment_id=1, fixes=[SubFix(at=1, text="scoubidou")], drop=[2])
    first = apply_edits(words_at([1, 2, 3]), edits, language="fr")[0]
    assert first.end == 2.4


def test_words_outside_every_speaker_span_count_as_streamer(tmp_path):
    # "start ten seconds earlier": the added seconds are not covered by the selector's labels.
    speakers = [SpeakerSpan(start=10, end=20, speaker="content")]
    ass = build_ass(words_at([2, 12]), speakers, [Span(start=0, end=20)], tmp_path / "s.ass", language="fr").read_text(encoding="utf-8")
    assert _ass_color(config.SUB_HIGHLIGHT) in next(line for line in ass.splitlines() if "w2" in line)


def test_voice_track_ignores_speaker_labels(tmp_path):
    from factory.paths import WorkDir
    from factory.subtitles import speakers_for
    vod = tmp_path / "2026-10-20_x.mp4"
    vod.write_bytes(b"")
    wd = WorkDir(vod, root=tmp_path / "w")
    labels = [SpeakerSpan(start=0, end=5, speaker="content")]
    assert speakers_for(wd, labels) == labels
    wd.mark_done("transcribe", source="voice")
    assert speakers_for(wd, labels) == []


def test_elisions_are_never_split_across_cues(tmp_path):
    ws = [Word(1, 1.1, " pour", 0.9), Word(1.1, 1.2, " l'", 0.9), Word(1.2, 1.6, " extrême", 0.9),
          Word(2, 2.1, " j", 0.9), Word(2.1, 2.2, "'ai", 0.9), Word(2.3, 2.6, " peut", 0.9), Word(2.6, 2.9, "-être", 0.9)]
    assert [w.word for w in glue_elisions(ws)] == [" pour", " l'extrême", " j'ai", " peut-être"]
    ass = build_ass(ws, [], [Span(start=0, end=5)], tmp_path / "s.ass", language="fr").read_text(encoding="utf-8")
    assert "l'extrême" in ass and "j'ai" in ass and "l'}" not in ass and "j}" not in ass


@pytest.mark.parametrize("lang,word,censored", [
    ("fr", "violer", True), ("fr", "rape", False),
    ("en", "rape", True), ("en", "raped", True), ("en", "suicidal", True), ("en", "nazis", True),
    ("en", "porn", True), ("en", "cocaine", True), ("en", "pedophile", True),
    ("en", "therapist", False), ("en", "grape", False), ("en", "scrape", False), ("en", "violer", False),
    ("en", "paedophiles", True), ("en", "pedo", True), ("en", "pedometer", False), ("en", "pedology", False),
    ("fr", "pédophile", True), ("fr", "pedophilie", True), ("fr", "pédos", True),
    ("fr", "pédologie", False), ("fr", "pédodontie", False),
])
def test_automatic_censor_follows_the_vod_language(lang, word, censored):
    out = apply_edits([Word(1.0, 1.2, f" {word}", 0.9)], None, language=lang)
    assert (out[0].word.strip() != word) == censored


# --- Preferences (docs/2026-11-02-preferences-design.md) ---

from conftest import FIXTURES  # noqa: E402
from factory.prefs import SubtitlePrefs, sub_metrics  # noqa: E402

GOLDEN_WORDS = [Word(t, t + 0.4, f" {w}", 0.9) for t, w in
                [(1.0, "non"), (1.5, "mais"), (2.0, "attends"), (2.5, "regarde"), (5.0, "c'est"), (5.5, "pas"),
                 (6.0, "possible"), (6.5, "franchement"), (9.0, "putain")]]
GOLDEN_SPEAKERS = [SpeakerSpan(start=0, end=4.8, speaker="streamer"), SpeakerSpan(start=4.8, end=7.0, speaker="content")]
GOLDEN_SPANS = [Span(start=0.5, end=7.5), Span(start=8.5, end=10.0)]


def golden(tmp_path, **prefs) -> str:
    out = write_ass(shown_words(GOLDEN_WORDS, GOLDEN_SPANS), GOLDEN_SPANS, tmp_path / "s.ass", None, GOLDEN_SPEAKERS,
                    language="fr", prefs=SubtitlePrefs(**prefs))
    return out.read_text(encoding="utf-8")


def dialogue_texts(ass: str) -> list[str]:
    return [line.split(",", 9)[9] for line in ass.splitlines() if line.startswith("Dialogue:")]


def test_defaults_are_byte_identical_to_0_3(tmp_path):
    assert golden(tmp_path) == (FIXTURES / "subs_default.ass").read_text(encoding="utf-8")


def test_font_and_size_in_style(tmp_path):
    style = next(line for line in golden(tmp_path, font="bebas", size=120).splitlines() if line.startswith("Style:"))
    assert style.startswith(f"Style: Sub,Bebas Neue,{round(config.SUB_FONTS['bebas'].ass_size * 1.2)},")


def test_one_word_mode_shows_one_word_per_event(tmp_path):
    hl = _ass_color(config.SUB_HIGHLIGHT)
    for text in dialogue_texts(golden(tmp_path, mode="one")):
        words = re.sub(r"\{[^}]*\}", "", text).split()
        assert len(words) == 1, text
    assert hl in dialogue_texts(golden(tmp_path, mode="one"))[0]


def test_group_size_follows_words(tmp_path):
    texts = dialogue_texts(golden(tmp_path, words=2))
    assert max(len(re.sub(r"\{[^}]*\}", "", t).split()) for t in texts) == 2


def test_highlight_off(tmp_path):
    ass = golden(tmp_path, highlight=False)
    texts = dialogue_texts(ass)
    assert _ass_color(config.SUB_HIGHLIGHT) not in ass
    assert len(texts) == 5  # one event per line: "non mais attends", "regarde", "c'est pas possible", ...
    content = next(t for t in texts if "possible" in t)
    assert content.count(_ass_color(config.SUB_HIGHLIGHT_CONTENT)) == 1  # the whole line, once
    assert _ass_color(config.SUB_HIGHLIGHT_CONTENT) not in texts[0]


def test_colors(tmp_path):
    ass = golden(tmp_path, text_color="#00FF00", highlight_color="#FF0000", content_color="#0000FF")
    assert ",&H0000FF00,&H0000FF00," in ass and "{\\c&H0000FF00&}" in ass
    assert "{\\c&H000000FF&}mais" in ass and "{\\c&H00FF0000&}pas" in ass


def test_y_is_clamped_to_the_safe_zone(tmp_path):
    assert f"\\pos(500,{config.SAFE_TOP_Y + 168})" in golden(tmp_path, y=100, size=140)
    assert "\\pos(500,1470)" in golden(tmp_path, y=1900)


def test_default_metrics_are_today_constants():
    m = sub_metrics(SubtitlePrefs())
    assert (m.family, m.ass_size, m.max_chars, m.max_words, m.y, m.band) == (
        "Anton", 104, 22, 3, 820, config.SUB_BAND)


@pytest.mark.parametrize("key", sorted(config.SUB_FONTS))
def test_max_line_fits_width_at_max_size(key):
    from test_fonts import pil_font
    m = sub_metrics(SubtitlePrefs(font=key, size=140))
    width = pil_font(config.SUB_FONTS[key], m.ass_size).getlength("MAIS C'EST PAS POSSIBLE ÇA"[:m.max_chars])
    assert width <= 2 * (config.SUB_POS[0] - config.SAFE_LEFT_X), (key, width)


# --- Final review: lines too wide for the screen (long words, wide fonts, big sizes) ---

def ass_for(tmp_path, text, **prefs):
    words = [Word(1.0, 1.4, f" {text}", 0.9)]
    spans = [Span(start=0, end=5)]
    return write_ass(words, spans, tmp_path / "w.ass", language="fr", prefs=SubtitlePrefs(**prefs)).read_text(
        encoding="utf-8")


def scale_of(text: str) -> int:
    m = re.search(r"\\fscx(\d+)\\fscy\1", text)
    return int(m.group(1)) if m else 100


@pytest.mark.parametrize("key,word", [("montserrat", "MALHEUREUSEMENT"), ("poppins", "MALHEUREUSEMENT"),
                                      ("luckiest", "malheureusement")])
def test_long_word_is_shrunk_to_fit(tmp_path, key, word):
    from factory.subtitles import line_width
    m = sub_metrics(SubtitlePrefs(font=key, size=140))
    width = line_width(key, m.ass_size, word)
    assert width > 2 * (config.SUB_POS[0] - config.SAFE_LEFT_X)  # the cases the review measured
    text = dialogue_texts(ass_for(tmp_path, word, font=key, size=140))[0]
    assert width * scale_of(text) / 100 <= 2 * (config.SUB_POS[0] - config.SAFE_LEFT_X)


def test_lines_below_the_buttons_fit_left_of_them(tmp_path):
    from factory.subtitles import line_width
    word = "personnellement"
    m = sub_metrics(SubtitlePrefs(font="montserrat", size=120, y=1300))
    width = line_width("montserrat", m.ass_size, word)
    right = config.SUB_POS[0] + width * scale_of(dialogue_texts(ass_for(tmp_path, word, font="montserrat", size=120,
                                                                         y=1300))[0]) / 100 / 2
    assert right <= config.SAFE_RIGHT_X


def test_short_lines_are_not_scaled(tmp_path):
    assert "\\fscx" not in ass_for(tmp_path, "salut", font="montserrat", size=140)


@pytest.mark.parametrize("key", list(config.SUB_FONTS))
def test_band_covers_the_fonts_line_height(key):
    m = sub_metrics(SubtitlePrefs(font=key, size=100, y=1000))
    assert m.y - m.band[0] >= config.SUB_FONTS[key].ass_size


def _cue_words(*specs):
    return [Word(start=s, end=s + 0.3, word=w, prob=0.9) for s, w in specs]


def _four():
    return _cue_words((1.0, " salut"), (2.5, " pin"), (3.0, " lapin"), (3.5, " monde"))


def test_cues_plain_words():
    cues = subtitle_cues(_four(), None, language="fr")
    assert [c.state for c in cues] == ["plain"] * 4
    assert [c.ats for c in cues] == [(1.0,), (2.5,), (3.0,), (3.5,)]
    assert all(c.text == c.whisper for c in cues)


def test_cues_fixed_and_censored():
    edits = SubtitleEdits(moment_id=1, fixes=[SubFix(at=2.5, text="pain")], censor=[3.0])
    cues = subtitle_cues(_four(), edits, language="fr")
    assert [c.state for c in cues] == ["plain", "fixed", "censored", "plain"]
    assert (cues[1].text, cues[1].whisper) == ("pain", "pin")
    assert cues[2].text == censor_word("lapin").strip()


def test_cues_auto_censored():
    word = "suicide"
    assert _sensitive(word, "fr")
    cues = subtitle_cues(_cue_words((1.0, " " + word)), None, language="fr")
    assert cues[0].state == "auto" and cues[0].text == censor_word(word)


def test_cues_glued_elision_lists_both_starts():
    cues = subtitle_cues(_cue_words((1.0, " j"), (1.2, "'ai")), None, language="fr")
    assert len(cues) == 1 and cues[0].text == "j'ai" and cues[0].ats == (1.0, 1.2)


def test_cues_dropped_word_is_listed():
    edits = SubtitleEdits(moment_id=1, drop=[3.0])
    cues = subtitle_cues(_four(), edits, language="fr")
    assert [c.state for c in cues] == ["plain", "plain", "dropped", "plain"]
    assert [c.text for c in cues if c.state != "dropped"] == [w.word.strip() for w in glue_elisions(
        apply_edits(_four(), edits, language="fr"))]


def test_cues_streamer_flag():
    edits = SubtitleEdits(moment_id=1, streamer=[2.5])
    assert [c.streamer for c in subtitle_cues(_four(), edits, language="fr")] == [False, True, False, False]


def test_cues_ignore_streamer_mark_on_a_word_no_longer_shown():
    edits = SubtitleEdits(moment_id=1, streamer=[0.2, 2.5])  # 0.2 s was trimmed away before the fix of prune_subs
    assert [c.streamer for c in subtitle_cues(_four(), edits, language="fr")] == [False, True, False, False]


def test_hand_set_voice_beats_the_speaker_labels(tmp_path):
    from factory.schemas import SubVoice
    speakers = [SpeakerSpan(start=0, end=10, speaker="streamer")]
    edits = SubtitleEdits(moment_id=1, voice=[SubVoice(at=6, voice="content")])
    words = words_at([1, 6])
    ass = build_ass(words, speakers, [Span(start=0, end=10)], tmp_path / "s.ass", edits, language="fr").read_text(encoding="utf-8")
    assert _ass_color(config.SUB_HIGHLIGHT_CONTENT) in next(line for line in ass.splitlines() if "w6" in line)
    assert _ass_color(config.SUB_HIGHLIGHT) in next(line for line in ass.splitlines() if "w1" in line)
    cues = subtitle_cues(words, edits, language="fr", speakers=speakers)
    assert [c.voice for c in cues] == ["streamer", "content"]
