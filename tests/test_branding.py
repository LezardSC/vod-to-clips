"""The logo and every image derived from it (OS icons, installer bitmaps, web and README copies)."""

import hashlib
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ICONS = ROOT / "app" / "src-tauri" / "icons"
# sha256 of Tauri's default 32x32.png, shipped up to 0.5.0.
TAURI_DEFAULT_32 = "d151f11e325f7502de0c739a2e51697aa569fd4701ae6e11fae1a3b4c7d5f157"


def test_source_logo_is_square_rgba():
    with Image.open(ASSETS / "logo.png") as im:
        assert im.mode == "RGBA"
        assert im.size == (3000, 3000)


def test_ico_has_small_sizes():
    with Image.open(ICONS / "icon.ico") as im:
        assert {(16, 16), (24, 24), (32, 32), (48, 48), (256, 256)} <= im.info["sizes"]


def test_nsis_bitmaps():
    # NSIS only takes plain 24-bit BMPs at these exact sizes.
    for name, size in (("nsis-header.bmp", (150, 57)), ("nsis-sidebar.bmp", (164, 314))):
        with Image.open(ICONS / name) as im:
            assert im.format == "BMP", name
            assert im.size == size, name
            assert im.mode == "RGB", name


def test_web_logos_are_small():
    for path, side in ((ROOT / "app" / "public" / "logo.png", 128), (ASSETS / "logo-256.png", 256)):
        with Image.open(path) as im:
            assert im.size == (side, side), path
            assert im.mode == "RGBA", path
        assert path.stat().st_size <= 100_000, path


def test_icons_are_not_tauri_default():
    assert hashlib.sha256((ICONS / "32x32.png").read_bytes()).hexdigest() != TAURI_DEFAULT_32


def test_logo_license_notice():
    text = (ASSETS / "README.md").read_text(encoding="utf-8")
    for needle in ("Hordake", "horzeau_", "not covered by the MIT license"):
        assert needle in text


def test_nsis_config_points_at_existing_images():
    conf = json.loads((ROOT / "app" / "src-tauri" / "tauri.bundle.windows.conf.json").read_text(encoding="utf-8"))
    nsis = conf["bundle"]["windows"]["nsis"]
    expected = {"headerImage": "icons/nsis-header.bmp", "sidebarImage": "icons/nsis-sidebar.bmp", "installerIcon": "icons/icon.ico", "uninstallerIcon": "icons/icon.ico"}
    for key, path in expected.items():
        assert nsis.get(key) == path, key
        assert (ROOT / "app" / "src-tauri" / path).is_file(), path


def test_license_excludes_logo():
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "not covered by this license" in license_text
    assert "Hordake" in license_text
    for readme in ("README.md", "README.fr.md"):
        text = (ROOT / readme).read_text(encoding="utf-8")
        assert "horzeau_" in text, readme
        assert 'src="assets/logo-256.png"' in text, readme


def test_nsis_header_logo_sits_left():
    # The NSIS template draws the header bitmap on the left of the page title, so the logo hugs its left edge.
    with Image.open(ICONS / "nsis-header.bmp") as im:
        left = Image.eval(im.convert("L"), lambda v: 255 if v < 250 else 0).getbbox()[0]
    assert left <= 8
