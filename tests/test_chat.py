import json

import pytest

from conftest import FIXTURES
from factory.chat import ChatUnavailable, download_chat, embedded_image, load_chat, parse_vod_id

SAMPLE = FIXTURES / "chat_sample.json"


def test_parse_vod_id():
    assert parse_vod_id("https://www.twitch.tv/videos/1234567890") == "1234567890"
    assert parse_vod_id("https://www.twitch.tv/videos/1234567890?t=1h2m") == "1234567890"
    assert parse_vod_id("1234567890") == "1234567890"
    assert parse_vod_id("https://www.twitch.tv/somestreamer") is None


def test_load_chat_filters_bots_and_applies_offset():
    raw = json.loads(SAMPLE.read_text(encoding="utf-8"))["comments"]
    human = next(c for c in raw if c["commenter"]["name"] != "wizebot" and c["content_offset_seconds"] > 10)
    msgs = load_chat(SAMPLE, offset=10.0)
    assert all(m.user != "wizebot" for m in msgs)
    m = next(m for m in msgs if m.id == human["_id"])
    assert m.t == pytest.approx(human["content_offset_seconds"] - 10.0)
    assert m.display == human["commenter"]["display_name"]


def test_load_chat_drops_messages_before_local_start():
    msgs = load_chat(SAMPLE, offset=10_000.0)
    assert msgs == []


def test_load_chat_drops_messages_after_duration():
    every = load_chat(SAMPLE, offset=0.0)
    cut = load_chat(SAMPLE, offset=0.0, duration=60.0)
    assert all(m.t <= 60.0 for m in cut)
    assert len(cut) < len(every)


def test_emote_fragments():
    msgs = load_chat(SAMPLE, offset=0.0)
    emote = next(m for m in msgs if any(e for _, e in m.fragments))
    assert ("555555585" in [e for _, e in emote.fragments])
    assert emote.color and emote.color.startswith("#")


def test_streamer_comes_from_the_chat_file(tmp_path):
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    login = data["streamer"]["login"]
    msgs = load_chat(SAMPLE, offset=0.0)
    assert any(m.is_streamer for m in msgs)
    assert all(m.is_streamer == (m.user == login) for m in msgs)
    data["streamer"]["login"] = "someone_else"
    other = tmp_path / "c.json"
    other.write_text(json.dumps(data), encoding="utf-8")
    assert not any(m.is_streamer for m in load_chat(other, offset=0.0))


def test_chat_without_streamer_block_loads(tmp_path):
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    del data["streamer"]
    p = tmp_path / "c.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    msgs = load_chat(p, offset=0.0)
    assert msgs and not any(m.is_streamer for m in msgs)


def test_embedded_images():
    png = embedded_image(SAMPLE, "emote", "555555585")
    assert png and png[:4] == b"\x89PNG"
    assert embedded_image(SAMPLE, "badge", "vip/1")[:4] == b"\x89PNG"
    assert embedded_image(SAMPLE, "emote", "nope") is None


@pytest.mark.realvod
def test_download_chat_bad_id_raises(tmp_path):
    with pytest.raises(ChatUnavailable):
        download_chat("1", tmp_path / "c.json")


def test_download_chat_unlaunchable_binary_raises(tmp_path, monkeypatch):
    exe = tmp_path / "TwitchDownloaderCLI.exe"
    exe.write_text("not a binary")
    exe.chmod(0o644)
    monkeypatch.setattr("factory.config.TWITCH_DOWNLOADER", exe)
    with pytest.raises(ChatUnavailable, match="cannot start"):
        download_chat("123", tmp_path / "c.json")


def test_download_chat_without_downloader_env_raises(tmp_path, monkeypatch):
    monkeypatch.setattr("factory.config.TWITCH_DOWNLOADER", None)
    with pytest.raises(ChatUnavailable, match="TWITCH_DOWNLOADER"):
        download_chat("123", tmp_path / "c.json")


def test_messages_round_trip(tmp_path):
    from factory.chat import ChatMessage, load_messages, save_messages

    msg = ChatMessage("id-1", 12.5, "viewer", "Viewer", "#FF0000", [("sub", "1")],
                      [("salut ", None), ("Kappa", "25")], False)
    path = tmp_path / "chat.json"
    assert load_messages(path) == []
    save_messages(path, [msg])
    assert load_messages(path) == [msg]
