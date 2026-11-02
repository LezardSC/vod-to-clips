import json

import pytest
from pydantic import ValidationError

from conftest import recipe_dict
from factory.checks import recipe_problems
from factory.paths import WorkDir
from factory.prefs import EditingPrefs, Preferences
from factory.schemas import Recipe

OFF = {"zooms": dict(zooms=[{"start": 2.0, "end": 4.0}]),
       "cuts": dict(spans=[{"start": 1.0, "end": 4.0}, {"start": 6.0, "end": 9.0}]),
       "popups": dict(popups=[{"comment_id": "c1", "at": 2.0}]),
       "hook": dict(hook="Il a pas osé")}


@pytest.fixture
def wd(mono_track_vod, tmp_path):
    wd = WorkDir(mono_track_vod, root=tmp_path / "work")
    wd.chat.write_text(json.dumps([{"id": "c1", "t": 2.0, "user": "v", "display": "V", "color": None, "badges": [],
                                    "fragments": [["hi", None]], "is_streamer": False, "body": "hi"}]))
    return wd


def recipe(**kw) -> Recipe:
    base = recipe_dict(spans=[{"start": 1.0, "end": 9.0}], hook="")
    base.update(kw)
    return Recipe.model_validate(base)


def set_off(wd, rule: str) -> None:
    wd.preferences.write_text(Preferences(editing=EditingPrefs(**{rule: False})).model_dump_json())


@pytest.mark.parametrize("rule", sorted(OFF))
def test_rule_off_is_reported(wd, rule):
    set_off(wd, rule)
    problems = recipe_problems(wd, recipe(**OFF[rule]))
    assert any("preferences" in p and f'"{rule}"' in p for p in problems), problems


@pytest.mark.parametrize("rule", sorted(OFF))
def test_waived_rule_passes(wd, rule):
    set_off(wd, rule)
    assert not [p for p in recipe_problems(wd, recipe(waived=[rule], **OFF[rule])) if "preferences" in p]


@pytest.mark.parametrize("rule", sorted(OFF))
def test_default_prefs_report_nothing(wd, rule):
    assert not [p for p in recipe_problems(wd, recipe(**OFF[rule])) if "preferences" in p]


def test_content_zooms_are_not_face_zooms(wd):
    set_off(wd, "zooms")
    r = recipe(zooms=[{"start": 2.0, "end": 4.0, "target": "content", "focus": {"x": 0, "y": 0, "w": 400, "h": 300}}])
    assert not [p for p in recipe_problems(wd, r) if "preferences" in p]


def test_old_recipe_without_waived_validates():
    assert Recipe.model_validate(recipe_dict()).waived == []


def test_waived_rejects_duplicates_and_unknown():
    with pytest.raises(ValidationError):
        recipe(waived=["zooms", "zooms"])
    with pytest.raises(ValidationError):
        recipe(waived=["music"])
