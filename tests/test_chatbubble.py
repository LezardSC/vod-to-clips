from PIL import Image

from conftest import FIXTURES
from factory.chat import ChatMessage, load_chat
from factory.chatbubble import render

SAMPLE = FIXTURES / "chat_sample.json"


def test_bubble_with_emote_has_alpha_and_fits(tmp_path):
    msg = next(m for m in load_chat(SAMPLE, 0.0) if any(e for _, e in m.fragments))
    img = Image.open(render(msg, SAMPLE, tmp_path / "b.png"))
    assert img.mode == "RGBA" and img.width <= 860
    assert img.getpixel((0, 0))[3] == 0          # rounded corner is transparent
    assert img.getpixel((img.width // 2, img.height // 2))[3] > 200


def test_long_message_wraps(tmp_path):
    msg = ChatMessage("x", 1.0, "pixelfan42", "PixelFan42", "#FF0000", [], [("mot " * 80, None)], False)
    short = ChatMessage("y", 1.0, "pixelfan42", "PixelFan42", "#FF0000", [], [("mot", None)], False)
    tall = Image.open(render(msg, SAMPLE, tmp_path / "l.png"))
    small = Image.open(render(short, SAMPLE, tmp_path / "s.png"))
    assert tall.width <= 860 and tall.height > 2 * small.height
