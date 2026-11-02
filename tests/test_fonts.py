import json
import math

import pytest
from fontTools.ttLib import TTFont
from PIL import ImageFont

from conftest import FIXTURES
from factory import config

FRENCH = "éèêàâçùûôîïœ«»’ÉÈÊÀÂÇÙÛÔÎÏŒ"
CALIBRATION = "ABCDEFGHIJKLMNOPQRSTUV"
FONTS = sorted(config.SUB_FONTS.items())


def pil_font(font: config.SubFont, ass_size: float) -> ImageFont.FreeTypeFont:
    """The Pillow font drawn like libass draws `ass_size`: libass sizes by OS/2 win ascent + descent, not by em."""
    t = TTFont(font.file)
    os2 = t["OS/2"]
    return ImageFont.truetype(str(font.file), round(ass_size * t["head"].unitsPerEm / (os2.usWinAscent + os2.usWinDescent)))


def cap_height(font: config.SubFont, size: int) -> int:
    box = pil_font(font, size).getbbox("H")
    return box[3] - box[1]


def test_proposed_fonts_are_bundled():
    assert set(config.SUB_FONTS) >= {"anton"}
    assert len(config.SUB_FONTS) >= 4  # a real choice, even if some proposed fonts fail coverage


@pytest.mark.parametrize("key,font", FONTS)
def test_every_font_has_its_licence_file(key, font):
    assert font.file.exists()
    stem = font.file.stem.split("-")[0].lower()
    licences = [p.name.lower() for p in config.FONTS_DIR.glob("*.txt")]
    assert any(stem in name and ("ofl" in name or "license" in name) for name in licences), stem


@pytest.mark.parametrize("key,font", FONTS)
def test_french_glyph_coverage(key, font):
    cmap = TTFont(font.file).getBestCmap()
    missing = [c for c in FRENCH if ord(c) not in cmap]
    assert not missing, f"{key} lacks {''.join(missing)}"


@pytest.mark.parametrize("key,font", FONTS)
def test_family_name_matches_the_file(key, font):
    names = TTFont(font.file)["name"]
    families = {str(r) for r in names.names if r.nameID in (1, 4, 16)}
    assert font.family in families, families


@pytest.mark.parametrize("key,font", FONTS)
def test_calibration_rules(key, font):
    anton = config.SUB_FONTS["anton"]
    assert abs(cap_height(font, font.ass_size) - cap_height(anton, anton.ass_size)) <= 2
    w = lambda f: pil_font(f, f.ass_size).getlength(CALIBRATION)
    assert abs(font.max_chars - math.floor(22 * w(anton) / w(font))) <= 1


def test_font_keys_fixture():
    assert json.loads((FIXTURES / "sub_fonts.json").read_text()) == sorted(config.SUB_FONTS)


@pytest.mark.parametrize("key,font", FONTS)
def test_app_preview_uses_the_same_font_numbers(key, font):
    import re
    ts = (FIXTURES.parent.parent / "app" / "src" / "prefs.ts").read_text(encoding="utf-8")
    m = re.search(rf'key: "{key}", family: "([^"]+)",.*?url: \w+, assSize: (\d+), lineEm: ([\d.]+), maxChars: (\d+)', ts)
    assert m, key
    t = TTFont(font.file)
    os2 = t["OS/2"]
    assert (m.group(1), int(m.group(2)), int(m.group(4))) == (font.family, font.ass_size, font.max_chars)
    assert abs(float(m.group(3)) - (os2.usWinAscent + os2.usWinDescent) / t["head"].unitsPerEm) < 0.001
    assert f"/{font.file.name}?url" in ts


@pytest.mark.parametrize("key,font", FONTS)
def test_line_em_matches_the_file(key, font):
    t = TTFont(font.file)
    os2 = t["OS/2"]
    assert abs(font.line_em - (os2.usWinAscent + os2.usWinDescent) / t["head"].unitsPerEm) < 0.001
