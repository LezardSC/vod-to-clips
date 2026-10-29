import importlib
import sys
from pathlib import Path

import pytest
from PIL import ImageFont

from factory import config


def test_config_env_overrides(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FACTORY_CLIPS", str(tmp_path / "clips"))
    monkeypatch.setenv("FACTORY_FONTS", str(tmp_path / "fonts"))
    try:
        importlib.reload(config)
        assert config.WORK_ROOT == tmp_path / "home" / "work"
        assert config.CLIPS_ROOT == tmp_path / "clips"
        assert config.FONTS_DIR == tmp_path / "fonts"
        assert config.SUB_FONT == tmp_path / "fonts" / "Anton-Regular.ttf"
    finally:
        monkeypatch.undo()
        importlib.reload(config)


@pytest.mark.parametrize("platform, clips", [("linux", Path.home() / "clips"),
                                              ("win32", Path.home() / "Videos" / "clips")])
def test_config_defaults(monkeypatch, platform, clips):
    for var in ("FACTORY_HOME", "FACTORY_CLIPS", "FACTORY_FONTS"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(sys, "platform", platform)
    try:
        importlib.reload(config)
        assert config.IS_WINDOWS == (platform == "win32")
        assert config.CLIPS_ROOT == clips
        assert config.FONTS_DIR == config.PROJECT / "factory" / "fonts"
        assert config.WORK_ROOT == config.PROJECT / "work"
    finally:
        monkeypatch.undo()
        importlib.reload(config)


def test_bundled_fonts_exist():
    for font in (config.SUB_FONT, config.BUBBLE_FONT, config.BUBBLE_FONT_REGULAR):
        assert font.is_file(), font
    # libass finds the subtitle font by the family name the ASS header gives.
    assert ImageFont.truetype(str(config.SUB_FONT), 10).getname()[0] == config.SUB_FONT_NAME


@pytest.mark.parametrize("environ, release, platform, expected", [
    ({}, "6.6.87.2-microsoft-standard-WSL2", "linux", True),
    ({"WSL_DISTRO_NAME": "Ubuntu"}, "6.8.0-45-generic", "linux", True),
    ({}, "6.8.0-45-generic", "linux", False),
    ({"FACTORY_WSL": "0"}, "6.6.87.2-microsoft-standard-WSL2", "linux", False),
    ({"FACTORY_WSL": "1"}, "6.8.0-45-generic", "linux", True),
    ({}, "10", "win32", False),
])
def test_detect_wsl(environ, release, platform, expected):
    assert config.detect_wsl(environ, release, platform) is expected
