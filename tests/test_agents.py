import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
AGENTS = ROOT / ".claude" / "agents"
SKILL_PATH = ROOT / ".claude" / "skills" / "clips" / "SKILL.md"


def test_no_channel_name_in_prompts():
    # The prompts must work for any streamer: the owner's channel (the LICENSE holder) never appears in them.
    owner = re.search(r"Copyright \(c\) \d+ (\S+)", (ROOT / "LICENSE").read_text(encoding="utf-8")).group(1).lower()
    for p in [*AGENTS.glob("*.md"), SKILL_PATH]:
        assert owner not in p.read_text(encoding="utf-8").lower(), p


@pytest.mark.parametrize("name", ["clip-selector", "clip-editor", "subtitle-checker"])
def test_viewer_text_follows_the_clip_language(name):
    text = (AGENTS / f"{name}.md").read_text(encoding="utf-8")
    assert "clip language" in text
    assert "**French**" not in text and "— French," not in text  # no hard-coded output language
    assert "French Twitch streamer" not in text


def test_subtitle_checker_has_rules_for_both_languages():
    text = (AGENTS / "subtitle-checker.md").read_text(encoding="utf-8")
    assert text.count("### French") == 2 and text.count("### English") == 2  # rule 1 and rule 2


def test_usage_says_lang_is_the_stream_language():
    usage = (Path(__file__).parents[1] / "docs" / "USAGE.md").read_text(encoding="utf-8")
    line = next(s for s in usage.splitlines() if "--lang fr" in s)
    assert "transcribed" in line, line


def test_usage_lists_the_manual_edits_the_card_offers():
    usage = (ROOT / "docs" / "USAGE.md").read_text(encoding="utf-8").splitlines()
    card = (ROOT / "app" / "src" / "screens" / "clipedit.ts").read_text(encoding="utf-8")
    trim = next(s for s in usage if s.startswith("- **Trim**"))
    steps = re.search(r"TRIM_STEPS = \[([^\]]*)\]", card).group(1).split(",")
    for step in (float(x) for x in steps):
        assert f"{'+' if step > 0 else '−'}{abs(step)}" in trim, (step, trim)
    subs = next(s for s in usage if s.startswith("- **Subtitles**")).lower()
    actions = set(re.findall(r'action: "(\w+)"', card))
    assert actions == {"fix", "censor", "uncensor", "drop", "add_before", "add_after", "reset",
                       "set_streamer", "set_content"}, actions
    for word in ("fix", "censor", "uncensor", "remove", "restore", "before", "after", "reset", "voice"):
        assert word in subs, (word, subs)


@pytest.mark.parametrize("name", ["clip-selector", "clip-editor"])
def test_no_boundary_falls_mid_sentence(name):
    # Streamers saw clips start or stop in the middle of a sentence.
    text = (AGENTS / f"{name}.md").read_text(encoding="utf-8")
    assert "never in the middle of a sentence" in text


def test_clip_editor_may_join_passages_outside_the_moment():
    text = (AGENTS / "clip-editor.md").read_text(encoding="utf-8")
    assert "outside the moment's window" in text
    assert "only what the streamer asked" in text


@pytest.mark.parametrize("path", [*AGENTS.glob("*.md"), SKILL_PATH], ids=lambda p: p.stem)
def test_only_factory_commands_and_no_transcript_filter(path):
    # In the app only `uv run python -m factory` may run: `cd`, `jq` and `python -c` were denied
    # and stopped the whole run.
    text = path.read_text(encoding="utf-8")
    assert "no `cd`" in text and "factory words" in text
    assert "uv run python -c" not in text


def test_clip_editor_has_a_revision_mode():
    # A correction to a finished clip must start from its recipe and change only what was asked.
    text = (AGENTS / "clip-editor.md").read_text(encoding="utf-8")
    assert "## Revision" in text and "factory diff" in text


def test_subtitle_checker_has_a_range_mode():
    # After a span change only the added seconds are proofread; earlier fixes and censoring stay.
    text = (AGENTS / "subtitle-checker.md").read_text(encoding="utf-8")
    assert "## Range mode" in text and "keep every existing entry" in text


def test_clip_editor_reads_the_preferences():
    text = (AGENTS / "clip-editor.md").read_text(encoding="utf-8")
    assert 'uv run python -m factory prefs "<vod path>"' in text
    for word in ("waived", "dead_time", "zoom_count", '"hook": ""'):
        assert word in text, word
    assert "~3 s" not in text  # the dead time comes from the preferences now


def test_subtitle_checker_keeps_streamer_entries():
    text = (AGENTS / "subtitle-checker.md").read_text(encoding="utf-8")
    assert "`streamer`" in text and "never add, change or remove" in text
    output = text.split("## Output")[1]
    assert "only when the file holds no `streamer` list" in output  # a bare file would wipe the hand edits


def test_clip_editor_revision_keeps_hand_edits():
    text = (AGENTS / "clip-editor.md").read_text(encoding="utf-8")
    assert "edited by hand" in text.split("## Revision")[1]
