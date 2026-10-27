import pytest

from factory import config, lang, page, prepare
from factory.cli import main


def test_default_language_is_english(monkeypatch):
    monkeypatch.delenv("FACTORY_LANG", raising=False)
    assert lang.tr("bonjour", "hello") == "hello"


@pytest.mark.parametrize("value, expected", [("en", "hello"), ("EN", "hello"), ("fr", "bonjour"), ("FR", "bonjour"), ("de", "hello")])
def test_factory_lang_selects_the_text(monkeypatch, value, expected):
    monkeypatch.setenv("FACTORY_LANG", value)
    assert lang.tr("bonjour", "hello") == expected


def test_prepare_step_labels_follow_the_language(monkeypatch):
    monkeypatch.setenv("FACTORY_LANG", "en")
    assert prepare.step_label("probe") == "Analysing the video"
    monkeypatch.setenv("FACTORY_LANG", "fr")
    assert prepare.step_label("probe") == "Analyse de la vidéo"
    for step in prepare.STEPS:
        monkeypatch.setenv("FACTORY_LANG", "en")
        assert prepare.step_label(step)


def test_moment_type_labels_follow_the_language(monkeypatch):
    monkeypatch.setenv("FACTORY_LANG", "en")
    assert page.type_label("big_reaction") == "Big reaction"
    monkeypatch.setenv("FACTORY_LANG", "fr")
    assert page.type_label("big_reaction") == "Grosse réaction"
    assert page.type_label("unknown_type") == "unknown_type"


def test_no_moments_sentence_follows_the_language(monkeypatch):
    monkeypatch.setenv("FACTORY_LANG", "en")
    assert "No moment" in page.no_moments()
    monkeypatch.setenv("FACTORY_LANG", "fr")
    assert "Aucun moment" in page.no_moments()


def test_cli_errors_follow_the_language(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("FACTORY_LANG", "en")
    vod = tmp_path / "a.mp4"
    vod.write_bytes(b"x")
    assert main(["prepare", str(vod), "--force", "nope"], work_root=tmp_path) == 2
    assert "unknown step" in capsys.readouterr().err


def test_machine_read_output_is_english_in_french(monkeypatch, mono_track_vod, tmp_path, capsys):
    from factory import transcribe
    monkeypatch.setattr(transcribe, "transcribe", lambda wav, out, model="large-v3", language="fr": (
        out.write_text('{"model": "fake", "device": "cpu", "segments": []}') or "cpu"))
    monkeypatch.setenv("FACTORY_LANG", "fr")
    assert main(["prepare", str(mono_track_vod)], work_root=tmp_path) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert last.startswith("Work dir: ")  # the GUI parses this line
