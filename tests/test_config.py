import importlib
import sys
from pathlib import Path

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
        assert config.SUB_FONT == tmp_path / "fonts" / "impact.ttf"
    finally:
        monkeypatch.undo()
        importlib.reload(config)


def test_config_defaults_unchanged_off_windows(monkeypatch):
    for var in ("FACTORY_HOME", "FACTORY_CLIPS", "FACTORY_FONTS"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    try:
        importlib.reload(config)
        assert not config.IS_WINDOWS
        assert config.CLIPS_ROOT == Path("/mnt/d/clips")
        assert config.FONTS_DIR == Path("/mnt/c/Windows/Fonts")
        assert config.WORK_ROOT == config.PROJECT / "work"
    finally:
        monkeypatch.undo()
        importlib.reload(config)
