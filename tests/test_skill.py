import re

from conftest import FIXTURES

SKILL = (FIXTURES.parent.parent / ".claude" / "skills" / "clips" / "SKILL.md").read_text(encoding="utf-8")


def test_skill_commands_match_the_app_allowlist():
    # The app pre-approves only `uv run python -m factory ...` (claude.rs ALLOWED_TOOLS): a command
    # with an env prefix would be refused in the headless --gui session.
    for block in re.findall(r"```bash\n(.*?)```", SKILL, re.S):
        for line in block.strip().splitlines():
            assert line.startswith("uv run python -m factory "), line


def test_factory_lang_prefix_is_for_the_terminal_only():
    rule = next(s for s in SKILL.split(". ") if "FACTORY_LANG=fr" in s)
    assert "not in `--gui`" in rule, rule


def test_skill_passes_the_clip_language():
    assert "Clip language:" in SKILL
    for agent in ("clip-selector", "clip-editor", "subtitle-checker"):
        dispatches = [m.group() for m in re.finditer(rf"[Dd]ispatch (the )?`{agent}`[^.]*", SKILL)]
        assert dispatches, agent
        assert all("clip language" in d for d in dispatches), dispatches
    assert "stay in the language of the VOD, which the agents handle" not in SKILL


def test_gui_turns_show_only_one_final_message():
    # The app showed Claude's narration between tool calls ("I check the moments, then...").
    assert "write no text between tool calls" in SKILL


def test_change_times_are_read_against_the_watched_preview():
    # Moving a start first, then applying "cut at 0:32" from the new start, cut endings nobody asked about.
    assert "the preview the streamer watched" in SKILL
    assert "Never shorten, lengthen or move a boundary the streamer did not ask about" in SKILL


def test_clip_review_converts_times_with_cliptime():
    # Streamers give times in the rendered clip, which has cuts: they must be converted before any change.
    assert "Clip changes:" in SKILL and "factory cliptime" in SKILL


def test_clip_review_reply_comes_from_the_diff():
    # The reply lists every change the diff shows, so an unasked change cannot hide.
    assert "factory diff" in SKILL and "factory prune-subs" in SKILL


def test_start_modes_are_documented():
    for mode in ("--start new", "--start moments", "--start clips"):
        assert mode in SKILL, mode


def test_title_only_change_does_not_render():
    assert "factory retitle" in SKILL


def test_retitle_runs_after_the_diff():
    # retitle updates the snapshot's title: run before diff, a title change would diff as "no change".
    review = SKILL[SKILL.index("## 8."):]
    assert review.index("factory diff") < review.index("factory retitle")


def test_locked_clip_file_is_not_routed_to_an_agent():
    review = SKILL[SKILL.index("## 8."):]
    rule = next(p for p in review.split("; ") if "cannot move" in p)
    assert "no agent" in rule and "no `RENDER:` line" in rule and "send the round again" in rule, rule


def test_retire_except_ids_are_comma_separated():
    assert "--except 1,3" in SKILL


def _section(title: str) -> str:
    start = SKILL.index(f"## {title}")
    nxt = SKILL.find("\n## ", start + 1)
    return SKILL[start:nxt if nxt > 0 else None]


def test_extract_records_the_preferences_and_is_not_run_in_review_rounds():
    assert "preferences" in _section("6. Edit and render")
    review = _section("8. Review finished clips")
    assert "factory extract" not in review
    assert "never run `extract`" in SKILL


def test_skill_review_reads_files_after_manual_edits():
    step8 = SKILL.split("## 8. Review finished clips")[1]
    assert "Edited by hand since the last round" in step8
    assert "factory edit" in step8 and "`streamer`" in step8


def test_hand_trimmed_moments_are_reread_in_the_validation_rounds():
    step5 = SKILL.split("## 5.")[1].split("## 6.")[0]
    assert "Edited by hand since the last round" in step5
    assert "moments.json" in step5.split("Edited by hand since the last round")[1]


AGENTS = FIXTURES.parent.parent / ".claude" / "agents"


def test_skill_mentions_instructions_and_cover():
    assert "instructions.txt" in SKILL
    assert "uv run python -m factory cover" in SKILL
    # the selector and the editor are both handed the instructions file
    for agent in ("clip-selector", "clip-editor"):
        dispatches = [m.group() for m in re.finditer(rf"[Dd]ispatch (the )?`{agent}`[^.]*", SKILL)]
        assert any("instructions" in d for d in dispatches), (agent, dispatches)


def test_selector_follows_instructions_without_lowering_the_bar():
    selector = (AGENTS / "clip-selector.md").read_text(encoding="utf-8")
    assert "instructions.txt" in selector
    assert "never lower the quality bar" in selector
    assert "never propose a moment outside" in selector
    assert "instructions.txt" in (AGENTS / "clip-editor.md").read_text(encoding="utf-8")


def test_new_moment_and_added_passage_are_covered_before_use():
    new_moment = next(l for l in SKILL.splitlines() if l.startswith("- New moment requested"))
    assert new_moment.index("factory cover") < new_moment.lower().index("read the transcript")
    passage = next(l for l in SKILL.splitlines() if l.startswith("- Adding a passage"))
    assert "factory cover" in passage
