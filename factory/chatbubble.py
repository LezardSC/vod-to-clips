"""Twitch-style chat message bubble rendered to a transparent PNG."""

import io
from pathlib import Path
from typing import Literal, NamedTuple

from PIL import Image, ImageDraw, ImageFont

from . import config
from .chat import ChatMessage, embedded_image, third_party_names

FONT_SIZE = 34
BADGE = 28
EMOTE = 36
PAD = 20
LINE_H = 46
RADIUS = 16
BG = (24, 24, 27, 230)
TEXT = (239, 239, 241, 255)
DEFAULT_NAME = "#9147FF"


def _img(data: bytes | None, size: int) -> Image.Image | None:
    if not data:
        return None
    im = Image.open(io.BytesIO(data))
    im.seek(0)  # animated GIF/WebP: first frame
    im = im.convert("RGBA")
    return im.resize((max(1, round(im.width * size / im.height)), size), Image.LANCZOS)


class Token(NamedTuple):
    kind: Literal["img", "name", "text"]
    val: Image.Image | str


class Placed(NamedTuple):
    kind: Literal["img", "name", "text"]
    val: Image.Image | str
    x: float
    line: int
    width: float


def _tokens(msg: ChatMessage, raw: Path) -> list[Token]:
    """Tokens in display order: badge/emote images, the author's name, text words."""
    out: list[Token] = []
    for name, version in msg.badges:
        im = _img(embedded_image(raw, "badge", f"{name}/{version}"), BADGE)
        if im:
            out.append(Token("img", im))
    out.append(Token("name", msg.display))
    out.append(Token("text", ":"))
    third = third_party_names(raw)
    for text, emote in msg.fragments:
        if emote:
            im = _img(embedded_image(raw, "emote", emote), EMOTE)
            out.append(Token("img", im) if im else Token("text", text.strip()))
            continue
        for word in text.split():
            im = _img(embedded_image(raw, "third_party", word), EMOTE) if word in third else None
            out.append(Token("img", im) if im else Token("text", word))
    return out


def render(msg: ChatMessage, raw_chat: Path, out: Path, max_w: int = 860) -> Path:
    bold = ImageFont.truetype(str(config.BUBBLE_FONT), FONT_SIZE)
    regular = ImageFont.truetype(str(config.BUBBLE_FONT_REGULAR), FONT_SIZE)
    space = regular.getlength(" ")
    inner = max_w - 2 * PAD
    placed, x, line = [], 0.0, 0
    for kind, val in _tokens(msg, raw_chat):
        font = bold if kind == "name" else regular
        w = val.width if kind == "img" else font.getlength(val)
        gap = 0 if (x == 0 or (kind == "text" and val == ":")) else space
        if x > 0 and x + gap + w > inner:
            x, line, gap = 0.0, line + 1, 0
        placed.append(Placed(kind, val, x + gap, line, w))
        x += gap + w
    width = int(min(max_w, max(p.x + p.width for p in placed) + 2 * PAD))
    height = (line + 1) * LINE_H + 2 * PAD - (LINE_H - FONT_SIZE) // 2
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, width - 1, height - 1), RADIUS, fill=BG)
    color = msg.color or DEFAULT_NAME
    for kind, val, px, ln, _ in placed:
        top = PAD + ln * LINE_H
        if kind == "img":
            img.alpha_composite(val, (int(PAD + px), int(top + (FONT_SIZE - val.height) // 2 + 4)))
        else:
            d.text((PAD + px, top), val, font=bold if kind == "name" else regular,
                   fill=color if kind == "name" else TEXT)
    img.save(out)
    return out
