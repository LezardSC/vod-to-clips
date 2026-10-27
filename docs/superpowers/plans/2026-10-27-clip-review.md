# Clip Review Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A second review round on rendered clips: the app shows the finished clips with a request box each, Claude applies minimal corrections, only those clips are re-rendered, old versions are kept, and reopening a VOD offers review / back to moments / start over.

**Architecture:** The factory gets an output module that owns the clips folder (record of rendered clips, versioning into `previous/`, publish after a successful ffmpeg run) plus small commands for the skill (`cliptime`, `diff`, `prune-subs`) and the app (`clips`, `retire`, `retitle`). The skill gains a clip-review step and a `--start` argument; `clip-editor` gets a revision mode and `subtitle-checker` a range mode. The Tauri pipeline gets two resting phases (`Choosing`, `Reviewing`), two events (`Resume`, `Clips`), a `resume_job` command and a lazy session bootstrap; the frontend gets a resume screen and a review screen.

**Tech Stack:** Python 3 + pydantic (factory, pytest), Rust/Tauri 2 (pipeline, `cargo test`), TypeScript/Vite (frontend, vitest), Claude Code skill/agent Markdown.

**Spec:** `docs/superpowers/specs/2026-10-27-clip-review-design.md` (read it first; `docs/2026-10-21-clip-factory-design.md` and `docs/2026-10-23-gui-app-design.md` stay authoritative for what it does not change).

## Global Constraints

- Branch `feat/clip-review` (from `0.2.1`); PR with `--base 0.2.1`. Never commit on `main`.
- No paid services; no Opus in the runtime flow; Python deps only in the uv venv (none new expected).
- Specs, agent prompts, code comments, commits in English. User-facing text in English by default, French when the language setting is French: every new factory message goes through `tr(fr, en)`, every new app string through `tr` (Rust) / `i18n.ts` (both languages).
- Machine-read stdout lines (`clip <id>: <file>`, `Work dir:`, `RENDER:`, JSON payloads, `Render done:` / `Render failed:`) are never translated.
- The skill and agents run only `uv run python -m factory ...` commands, each alone and as written (`tests/test_skill.py`, `tests/test_agents.py` guard this).
- Current clip keeps the name `<NN>_<slug of post_title>.mp4` (+ `.txt`, `_safezone.png`) in the output folder; old versions go to `previous/<NN>_<slug>.v<n>.mp4`, `.v<n>.txt`, `.v<n>_safezone.png`, `n` = next free number for that exact name. Files are matched by clip id.
- Never commit real viewer names, chat messages or stream captures.
- Tests: `uv run pytest -q -m "not realvod"`; `cd app && npx vitest run`; `cd app/src-tauri && cargo test`.

## Review Focus

1. **A render that fails after the old clip was retired** — the streamer expects the current clip to still be there. Pinned in Task 1 (`test_failed_render_keeps_current_clip`).
2. **The clip file is open in the app's video player when it gets replaced** (Windows locks it) — expected: the app releases its players before sending a round, and if a move still fails the factory says which file to close instead of a traceback. Pinned in Task 1 (`test_retire_locked_file_reports_it`) and Task 7 (`review_send_releases_videos`).
3. **The streamer deleted or moved a clip by hand** — the record points at a missing file; expected: `clips` leaves it out and retiring it is a no-op, no crash. Pinned in Task 1 (`test_record_ignores_missing_files`).
4. **The stored Claude session expired before the first review round** — expected: a new conversation resumes the review (`--start clips`), never a new moment selection. Pinned in Task 6 (`review_round_without_session_bootstraps_clips`).
5. **A clip time the streamer gives is past the end, negative, or written `1:02` / `0:12.5` / `12`** — expected: all three formats parse; out-of-range gives a clear error naming the clip length. Pinned in Task 2 (`test_parse_clip_time_formats`, `test_cliptime_past_end_errors`).

---

### Task 1: Output module — record, versioning, publish

**Files:**
- Create: `factory/output.py`
- Modify: `factory/render.py` (move `slug` out; `render_clip` renders into `render/<id>/` then publishes; `_safezone` writes into the tmp dir)
- Modify: `factory/paths.py` (`WorkDir.rendered` = `d / "rendered.json"`)
- Test: `tests/test_output.py`; update `tests/test_render.py` imports of `slug` if any

**Interfaces:**
- Produces (all in `factory/output.py`):
  - `slug(text: str, max_len: int = 40) -> str` (moved verbatim from render.py; render.py imports it)
  - `class ClipFiles(_M)`: `mp4: str`, `txt: str`, `safezone: str`, `recipe: dict | None = None`, `subs: dict | None = None` (pydantic, in `schemas.py` next to the other models; `recipe`/`subs` are the snapshot at publish time, used by Task 4's diff)
  - `class RenderedClips(_M)`: `clips: dict[int, ClipFiles] = {}`
  - `load_rendered(wd: WorkDir) -> RenderedClips` — reads `wd.rendered`; when missing, rebuilds from `wd.recipes_dir` (`<id>.json`) + `wd.output_dir / f"{id:02d}_{slug(post_title)}.mp4"` if that file exists (snapshot `None`), and saves it. Entries whose mp4 no longer exists are left out of the returned value (not deleted from disk).
  - `save_rendered(wd: WorkDir, rec: RenderedClips) -> None`
  - `retire(wd: WorkDir, moment_id: int) -> list[Path]` — moves the clip's current mp4/txt/safezone that exist into `wd.output_dir / "previous"` as `<stem>.v<n>.mp4`, `<stem>.v<n>.txt`, `<stem>.v<n>_safezone.png`; removes the id from the record; returns the new paths. `OSError` on a move → `OutputError(tr(...))` naming the file and saying to close it (e.g. in the app's player) and retry.
  - `next_version(previous: Path, stem: str) -> int` — 1 + highest `n` among `previous/<stem>.v<n>.*`, 1 if none.
  - `publish(wd: WorkDir, moment_id: int, video: Path, safezone: Path, recipe: Recipe) -> Path` — `retire` first, then moves `video` to `output_dir/<NN>_<slug>.mp4`, `safezone` to `<stem>_safezone.png`, writes `.txt` (`f"{post_title}\n\n{post_description}\n"`, utf-8, unchanged format), records `ClipFiles` with `recipe=recipe.model_dump()` and `subs` = content of `wd.subs(id)` if it exists. Returns the mp4 path.
  - `class OutputError(Exception)`
- `render_clip(wd, moment_id) -> Path` keeps its signature; ffmpeg writes `tmp / "clip.mp4"`, safezone `tmp / "safezone.png"`, then `return publish(...)`. `cli._cmd_render` / `_cmd_demo_render` also catch `OutputError`.

- [ ] **Step 1: Write the failing tests** in `tests/test_output.py` (reuse the `wd` fixture pattern from `tests/test_render.py`: `config.CLIPS_ROOT` monkeypatched to `tmp_path/"clips"`; for non-render tests write fake mp4/png bytes instead of running ffmpeg):

```python
def test_publish_first_time_writes_current_files(wd, tmp_path): ...
    # out == output_dir/"01_le-titre-test.mp4"; .txt == "Le titre test\n\nUne description. #test\n";
    # "01_le-titre-test_safezone.png" exists; load_rendered(wd).clips[1].mp4 == str(out); no previous/ dir
def test_publish_again_moves_old_version_to_previous(wd): ...
    # second publish: previous/01_le-titre-test.v1.mp4, .v1.txt, .v1_safezone.png hold the FIRST bytes; third → .v2.*
def test_title_change_renames_and_versions_old_name(wd): ...
    # publish with post_title "A", then "B": current is 01_b.mp4, previous/01_a.v1.mp4 exists, 01_a.mp4 gone
def test_versions_never_collide_across_vods_same_date(wd, other_wd): ...
    # two WorkDirs, same output_dir, both publish id 1 twice with the same title → previous has .v1 and .v2, nothing overwritten
def test_record_ignores_missing_files(wd): ...
    # publish, delete the mp4 by hand → load_rendered(wd).clips == {}; retire(wd, 1) == [] and does not raise
def test_legacy_record_rebuilt_from_recipes(wd): ...
    # no rendered.json, recipes/1.json with post_title "Le titre test", output_dir/"01_le-titre-test.mp4" present
    # → clips[1].mp4 points at it, recipe snapshot is None; rendered.json now exists
def test_retire_locked_file_reports_it(wd, monkeypatch): ...
    # monkeypatch shutil.move (or Path.replace, whichever output.py uses) to raise PermissionError → OutputError whose text contains the file name
```

and in `tests/test_render.py`:

```python
def test_failed_render_keeps_current_clip(wd, monkeypatch): ...
    # render once (real ffmpeg, marked slow like the other render tests), then make ffmpeg raise FfmpegError
    # → RenderError; the first 01_*.mp4 is still in output_dir and previous/ does not exist
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest -q tests/test_output.py tests/test_render.py::test_failed_render_keeps_current_clip`
Expected: FAIL (`ModuleNotFoundError: factory.output`).

- [ ] **Step 3: Implement `factory/output.py`, the two models in `schemas.py`, `WorkDir.rendered`, and switch `render_clip` to tmp output + `publish`.** Use `os.replace`/`shutil.move` per file; create `previous/` only when something is retired.

- [ ] **Step 4: Run the tests**

Run: `uv run pytest -q -m "not realvod" tests/test_output.py tests/test_render.py tests/test_demo.py`
Expected: PASS.

- [ ] **Step 5: Commit** — `feat(factory): keep previous clip versions and record rendered clips`

---

### Task 2: Clip time → VOD time (`factory cliptime`)

**Files:**
- Modify: `factory/geometry.py` (next to `out_time`)
- Modify: `factory/cli.py` (new `cliptime` subcommand)
- Test: `tests/test_geometry.py`, `tests/test_cli_cliptime.py`

**Interfaces:**
- Produces:
  - `parse_clip_time(s: str) -> float` in `geometry.py` — accepts `"12"`, `"12.5"`, `"0:12"`, `"1:02:03"`, `"0:12.5"`; `ValueError` otherwise.
  - `clip_to_vod(t: float, spans: list[Span]) -> tuple[float, int] | None` — VOD second and 0-based span index; a time exactly on a cut belongs to the **later** span (its start); `t == total` maps to the last span's end; `None` when `t < 0` or `t > total`.
  - CLI: `uv run python -m factory cliptime "<vod>" <id> <t> [<t> ...]` — one line per time, English and machine-readable, e.g. `0:12 -> 3761.40 s (part 2 of 3)`, with ` at a cut (part 1 ends 3755.00 s)` appended when `t` is within 0.05 s of a cut, and a final line `clip length: 47.30 s`. Past the end / unparsable → stderr `tr(...)` naming the clip length, exit 2.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_geometry.py
SPANS = [Span(start=100, end=110), Span(start=200, end=220)]
def test_clip_to_vod_inside_each_span():
    assert clip_to_vod(5, SPANS) == (105, 0)
    assert clip_to_vod(15, SPANS) == (205, 1)
def test_clip_to_vod_on_a_cut_is_the_later_span():
    assert clip_to_vod(10, SPANS) == (200, 1)
def test_clip_to_vod_bounds():
    assert clip_to_vod(0, SPANS) == (100, 0)
    assert clip_to_vod(30, SPANS) == (220, 1)
    assert clip_to_vod(30.01, SPANS) is None and clip_to_vod(-1, SPANS) is None
def test_clip_to_vod_inverts_out_time():
    for t in (0, 3.3, 9.99, 10.5, 29): assert out_time(clip_to_vod(t, SPANS)[0], SPANS) == pytest.approx(t)
def test_parse_clip_time_formats():
    assert parse_clip_time("12") == 12 and parse_clip_time("0:12.5") == 12.5 and parse_clip_time("1:02:03") == 3723
    with pytest.raises(ValueError): parse_clip_time("12s")

# tests/test_cli_cliptime.py (work dir with moments.json + recipes/1.json, spans as SPANS; no VOD decode needed)
def test_cliptime_prints_vod_times(wd, capsys): ...   # args "0:05" "0:10" → lines contain "105.00 s (part 1 of 2)" and "200.00 s (part 2 of 2) at a cut"
def test_cliptime_past_end_errors(wd, capsys): ...    # "0:31" → exit 2, stderr contains "30.0"
```

- [ ] **Step 2: Run them** — `uv run pytest -q tests/test_geometry.py tests/test_cli_cliptime.py` → FAIL (import errors).
- [ ] **Step 3: Implement** `parse_clip_time`, `clip_to_vod`, `_cmd_cliptime` (register in `COMMANDS` and the parser).
- [ ] **Step 4: Run them** — same command → PASS.
- [ ] **Step 5: Commit** — `feat(factory): cliptime converts rendered-clip times to VOD times`

---

### Task 3: App-facing commands — `clips`, `retire`, `retitle`

**Files:**
- Modify: `factory/cli.py`, `factory/output.py`
- Test: `tests/test_cli_clips.py`

**Interfaces:**
- Consumes: Task 1 `load_rendered`, `retire`, `publish`, `slug`, `OutputError`.
- Produces:
  - `uv run python -m factory clips "<vod>"` → stdout one JSON object: `{"moments": <count in moments.json, 0 if absent>, "clips": [{"id", "file", "title", "description", "duration"}]}`, clips sorted by id, only those whose mp4 exists; `title`/`description` from `recipes/<id>.json`, `duration` = `Recipe.total()` rounded to 0.1. Works when `moments.json` is absent.
  - `uv run python -m factory retire "<vod>" [--except <ids>]` → retires every recorded clip, or every one not in `--except`; prints `retired <id>: <new mp4 path>` per clip; nothing to do → exit 0, no output.
  - `retitle(wd: WorkDir, moment_id: int) -> Path` in output.py + `uv run python -m factory retitle "<vod>" <id>` → for a title/description-only change: copies the current mp4/safezone into `previous/` as the next version (with the old `.txt`), renames the current files to the new slug, rewrites `.txt` from the recipe, updates the record (snapshot recipe too); prints `clip <id>: <file>` (same machine-read format as render). Unknown id → exit 2.

- [ ] **Step 1: Write the failing tests**

```python
def test_clips_lists_rendered_with_titles(wd, capsys): ...   # two published fakes → JSON clips ids [1, 2], durations from recipes
def test_clips_without_moments_is_empty(wd, capsys): ...     # fresh work dir → {"moments": 0, "clips": []}
def test_retire_except_keeps_listed(wd): ...                 # clips 1,2,3 → retire --except 2 → only 2 left in record and output_dir
def test_retitle_renames_and_versions(wd, capsys): ...       # recipe title "A"→"B": 01_b.mp4 has the old bytes, previous/01_a.v1.mp4 too, .txt starts "B\n"
```

- [ ] **Step 2: Run** — `uv run pytest -q tests/test_cli_clips.py` → FAIL.
- [ ] **Step 3: Implement** the three commands (catch `OutputError` → stderr, exit 2).
- [ ] **Step 4: Run** → PASS; also `uv run pytest -q -m "not realvod" tests/test_cli_errors.py`.
- [ ] **Step 5: Commit** — `feat(factory): clips, retire and retitle commands for the review screen`

---

### Task 4: Revision guards — `diff` and `prune-subs`

**Files:**
- Create: `factory/revision.py`
- Modify: `factory/cli.py`
- Test: `tests/test_revision.py`

**Interfaces:**
- Consumes: Task 1 `ClipFiles.recipe` / `.subs` snapshots; `subtitles.clip_words`, `apply_edits`.
- Produces:
  - `recipe_changes(old: dict, new: dict) -> list[str]` — one English line per changed field, with numbers: `start: 3764.20 -> 3761.20 (-3.00 s)` (first span start), `end: … (+x s)` (last span end), `cut 1: 3790.00-3794.50 -> …`, `cuts: 1 -> 2`, `zoom +3770.00-3772.00` / `zoom -…`, `popup +<comment_id> at …`, `hook: "a" -> "b"`, `hook_duration`, `post_title`, `post_description` (quoted). Empty list when equal.
  - `subs_changes(old: dict | None, new: dict | None) -> list[str]` — `fix +3780.12 "pain"`, `fix -…`, `censor +…`, `drop +…`.
  - `uv run python -m factory diff "<vod>" <id>` — prints both lists against the snapshot of the last render; `no change` when empty; `no snapshot: rendered before 0.2.1` (exit 0) when the record has none.
  - `prune_subs(wd: WorkDir, moment_id: int) -> list[str]` + `uv run python -m factory prune-subs "<vod>" <id>` — removes fixes/censor/drop whose word the clip no longer shows (after a spans change), writes `subs/<id>.json`, prints one line per removed entry; then `check subs` passes for the remaining ones.

- [ ] **Step 1: Write the failing tests**

```python
def test_start_moved_three_seconds_earlier():
    assert recipe_changes(R(spans=[(100, 110)]), R(spans=[(97, 110)])) == ["start: 100.00 -> 97.00 (-3.00 s)"]
def test_identical_recipes_have_no_change(): assert recipe_changes(R(), R()) == []
def test_zoom_moved_lists_removed_and_added(): ...   # ["zoom -105.00-106.00", "zoom +107.00-108.00"]
def test_title_change_is_quoted(): ...               # ['post_title: "A" -> "B"']
def test_subs_single_fix_added(): assert subs_changes({"moment_id":1}, {"moment_id":1,"fixes":[{"at":3.0,"text":"pain"}]}) == ['fix +3.00 "pain"']
def test_diff_without_snapshot_says_so(wd, capsys): ...
def test_prune_subs_drops_entries_outside_new_spans(wd): ...  # fix at 2.0 kept, censor at 3.5 removed after spans become [1.0, 3.2]
```

(`R(**kw)` = a small helper building a recipe dict from `conftest.recipe_dict`.)

- [ ] **Step 2: Run** — `uv run pytest -q tests/test_revision.py` → FAIL.
- [ ] **Step 3: Implement** `factory/revision.py` and the two commands.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** — `feat(factory): diff and prune-subs guard clip revisions`

---

### Task 5: Skill and agents

**Files:**
- Modify: `.claude/skills/clips/SKILL.md`
- Modify: `.claude/agents/clip-editor.md`, `.claude/agents/subtitle-checker.md`
- Test: `tests/test_skill.py`, `tests/test_agents.py`

**Interfaces:**
- Consumes: commands from Tasks 2–4 (`cliptime`, `diff`, `prune-subs`, `clips`, `retitle`); the app's messages from Task 6/7: `Clip changes: [<id>] <request>; ...; [note] <note>.` and start prompt flag `--start new|moments|clips`.
- Produces (skill contract the app relies on):
  - `argument-hint` gains `[--start new|moments|clips]`. In GUI mode: `--start new` → redo selection without asking (the app already retired old clips); `--start moments` → reuse `moments.json` without asking, reply one short sentence, stop (the app already shows the moments); `--start clips` → find `<WD>`, reply one short sentence that the finished clips are ready for changes, stop. Without `--start` → today's behaviour; in the terminal the reuse question becomes three-way when `factory clips` lists clips (review finished clips / back to moments / start over), with "start over" running `factory retire "<vod>"` and dropping moments at `keep` running `factory retire "<vod>" --except <ids>`.
  - New **step 8 — Review finished clips**, entered by a `Clip changes:` message (GUI) or a correction about a rendered clip after step 7 (terminal). Rules, each a sentence in the skill:
    1. Every time in a request is a time in the rendered clip; convert all of the round's times with `factory cliptime` **before** changing anything. Relative requests ("3 s earlier") move the boundary by exactly that much in VOD seconds.
    2. Routing per spec §5.2: start/end, cuts, zooms, hook, pop-ups → `clip-editor` in revision mode (request verbatim + cliptime output); one subtitle word → edit `<WD>/subs/<id>.json` directly (find the word with `factory subs`), then `check subs`; framing → layout file or `layout-checker`; title/description → edit the recipe's two fields, `check recipe`, `factory retitle` (GUI: this is a factory command the skill may run; no `RENDER:` for that id); not visible → `frame-scout` then revision.
    3. A start/end change is also written to `moments.json` (`start`/`end`, `speakers` extended/trimmed), then `check moments`.
    4. After any spans change: `factory prune-subs`, then `subtitle-checker` in range mode on the added seconds only.
    5. Before replying, run `factory diff` for every changed id; the reply (one or two plain sentences per clip, numbers in clip time and VOD time, no file/command/agent names) is built from it; an unasked change in the diff is undone before rendering.
    6. GUI: end with `RENDER: <ids>` listing only re-rendered ids (omit the line when only titles changed); terminal: `factory render --ids <ids>`.
  - `clip-editor.md` new section **Revision (finished clips)**: input says `revision`, the ids, the request verbatim and the `cliptime` lines; start from the existing `recipes/<id>.json`; change only the fields the request names; never re-pick spans, zooms, hook or title not mentioned; no "context" padding on a relative time move; validate with `check recipe`; report with the `factory diff` output.
  - `subtitle-checker.md` new section **Range mode**: input `only <start>-<end>` (VOD seconds); proofread/censor only words starting in that range; keep every existing entry of `subs/<id>.json`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_skill.py
def test_clip_review_converts_times_with_cliptime():
    assert "Clip changes:" in SKILL and "factory cliptime" in SKILL
def test_clip_review_reply_comes_from_the_diff():
    assert "factory diff" in SKILL and "factory prune-subs" in SKILL
def test_start_modes_are_documented():
    for mode in ("--start new", "--start moments", "--start clips"): assert mode in SKILL
def test_title_only_change_does_not_render():
    assert "factory retitle" in SKILL
# tests/test_agents.py
def test_clip_editor_has_a_revision_mode():  # "## Revision" in clip-editor.md and "factory diff" in it
def test_subtitle_checker_has_a_range_mode(): # "## Range mode" in subtitle-checker.md and "keep every existing entry" in it
```

- [ ] **Step 2: Run** — `uv run pytest -q tests/test_skill.py tests/test_agents.py` → new tests FAIL.
- [ ] **Step 3: Edit the three Markdown files** per the contract above, keeping the existing tone and the "factory commands only" rules; every new bash block line starts with `uv run python -m factory `.
- [ ] **Step 4: Run** → all PASS (including the existing allowlist test).
- [ ] **Step 5: Commit** — `feat(skill): review and correct finished clips`

---

### Task 6: Pipeline — resume choice, review phase, lazy session

**Files:**
- Modify: `app/src-tauri/src/pipeline.rs`, `app/src-tauri/src/commands.rs`, `app/src-tauri/src/lib.rs` (register `resume_job`)
- Modify: `app/src-tauri/tests/fixtures/fake_factory.sh` and `.cmd` (answer `clips`, `retire`; log as today)
- Test: `pipeline.rs` `mod tests`

**Interfaces:**
- Consumes: factory `clips` JSON (Task 3), `retire [--except]`; skill `--start` (Task 5).
- Produces:
  - `Phase::Choosing`, `Phase::Reviewing` (serialized `kind` strings as for the others).
  - `Event::Resume { moments: u32, clips: u32 }` (emitted as `resume`), `Event::Clips(Value)` (emitted as `clips`, payload = `factory clips` stdout).
  - `#[derive(Clone, Copy, Debug, PartialEq, Deserialize)] #[serde(rename_all = "lowercase")] pub enum Start { New, Moments, Clips }`; `start_prompt(vod, twitch, lang, start: Option<Start>)` appends ` --start <mode>` when `Some`.
  - `Pipeline::resume_job(&self, start: Start) -> Result<(), String>` + Tauri command `resume_job { start: "new"|"moments"|"clips" }`.
  - `Job` gains `start: Option<Start>` and `clips_shown: bool`.
- Behaviour:
  1. `run_job`: after prepare, run `factory clips`. If `moments == 0` and no clips → today's path (`converse(start_prompt(.., None))`). Otherwise emit `Resume`, rest in `Choosing`.
  2. `resume_job(Clips)`: `show_clips()` (runs `factory clips`, sets `clips_shown`, emits `Clips`) → rest `Reviewing`. `resume_job(Moments)`: `show_moments()` (today's code). `resume_job(New)`: `factory retire <vod>`, `forget_session()`, `Selecting`, `converse(start_prompt(.., Some(New)))`. Store the choice in `job.start`.
  3. `send` with no session but a job with `start` set: one bootstrap turn `start_prompt(.., job.start)` (its session is saved), then `converse(text, session)`. A `No conversation found` during a review or moments round restarts with `job.start` (or `Moments`/`Clips` according to `clips_shown`/`moments_shown`), never with `New`.
  4. `confirm_selection(ids)`: when the job came from a `Resume`, run `factory retire <vod> --except <ids>` before sending `keep`.
  5. `converse`: after a render loop ends successfully → `show_clips()` and rest `Reviewing` (replaces `Outcome::done`). A turn without render while `clips_shown` → `show_clips()` again (title-only change), not the "stopped before making the clips" failure. `stopped()` with files keeps today's `Done` path.

- [ ] **Step 1: Write the failing tests** (pattern of the existing ones: `Env::new`, `until_rest`, `claude_calls()`, `env.log()`; set `FAKE_CLIPS` to a JSON file the fake factory prints for `clips`):

```rust
#[test] fn reopen_with_clips_offers_the_choice()          // FAKE_CLIPS = {"moments":2,"clips":[{id:1,...}]} → events contain Resume{moments:2,clips:1}, last phase Choosing, no claude call
#[test] fn fresh_vod_skips_the_choice()                   // FAKE_CLIPS = {"moments":0,"clips":[]} → claude called with no "--start"
#[test] fn resume_clips_shows_clips_without_claude()      // resume_job(Clips) → Clips event, phase Reviewing, claude_calls() empty
#[test] fn resume_new_retires_then_selects()              // log has "retire" before "/clips ... --start new"
#[test] fn review_round_without_session_bootstraps_clips() // no session file; resume Clips; send_message("Clip changes: [1] start 3 s earlier.") → first claude call ends "--start clips|", second is the message resumed on the fixture's session
#[test] fn render_after_review_round_shows_clips_again()  // fixture with RENDER: 1 → log has "render" then "clips"; last phase Reviewing; no Done event
#[test] fn turn_without_render_in_review_shows_clips()    // FAKE_FIXTURE without RENDER while clips_shown → Clips emitted, not Failed
#[test] fn keep_after_resume_retires_dropped_clips()      // resume Moments, confirm_selection([2]) → log has "retire", "--except", "2" before the keep turn
```

- [ ] **Step 2: Run** — `cd app/src-tauri && cargo test pipeline` → new tests FAIL (compile errors first).
- [ ] **Step 3: Implement** the phases, events, `Start`, `resume_job`, bootstrap, retire calls and the post-render review; extend both fake_factory scripts (`clips` → `cat "$FAKE_CLIPS"` or `{"moments":0,"clips":[]}` when unset; `retire` → exit 0).
- [ ] **Step 4: Run** — `cargo test` → all PASS (existing tests that asserted `Done` after a render now assert `Reviewing` + `Clips`; update them, keeping their intent).
- [ ] **Step 5: Commit** — `feat(app): resume choice and clip review phase in the pipeline`

---

### Task 7: Frontend — resume screen, review screen

**Files:**
- Create: `app/src/screens/resume.ts`, `app/src/screens/review.ts` (+ `review.test.ts`, `resume.test.ts`)
- Modify: `app/src/api.ts`, `app/src/main.ts`, `app/src/i18n.ts`, `app/src/styles.css`

**Interfaces:**
- Consumes: Task 6 events `resume` `{moments, clips}`, `clips` `{moments, clips: Clip[]}`, phases `Choosing` / `Reviewing`, command `resume_job`.
- Produces:
  - `api.ts`: `Phase` kinds gain `"Choosing" | "Reviewing"`; `type Clip = { id: number; file: string; title: string; description: string; duration: number }`; `type Resume = { moments: number; clips: number }`; `realApi.resumeJob(start: "new" | "moments" | "clips")`.
  - `review.ts`: `clipChangeMessage(requests: ChangeRequest[], note: string): string` → `` `Clip changes: ${parts.join("; ")}.` `` with parts `[id] text` and `[note] text` (reuse `ChangeRequest` and `changeRequests` from validate.ts); `showReview(root, clips, { send, finish, cancel }): ReviewView` with `say(text)`, `setBusy(busy)`, `setClips(clips)`; each card: `id. title — duration`, `<video>` with `convertFileSrc(file) + ?v=<now>`, description, `textarea[data-id]`; a note box; buttons "Send changes" (disabled when nothing written) and "Finished".
  - `releaseVideos(root: ParentNode): void` — for every `video`: `pause()`, `removeAttribute("src")`, `load()`; called before every send.
  - `resume.ts`: `showResume(root, r: Resume, pick: (start) => void)` — up to three buttons; "Review the finished clips" only when `r.clips > 0`.
  - `main.ts`: `Screen` gains `"resume" | "review"`; `Choosing` → resume screen; `Reviewing` → review screen with `lastClips`; while a review round runs (Editing/Rendering) stay on the review screen busy, like validate does for chat turns; "Finished" → done screen with `files = lastClips.map(c => c.file)` and message `t("clipsReady")`.
  - i18n keys (en / fr): `resumeTitle` "This VOD was already worked on" / "Cette VOD a déjà été traitée", `resumeClips` "Review the finished clips" / "Revoir les clips terminés", `resumeMoments` "Back to the moment preview" / "Revenir à l'aperçu des moments", `resumeNew` "Start over" / "Tout recommencer", `clipChangePlaceholder` "A change for this clip?" / "Un changement pour ce clip ?", `sendClipChanges` "Send changes" / "Envoyer les changements", `finished` "Finished" / "Terminé", `clipsReady` "Your clips are ready." / "Tes clips sont prêts.", `newClipsReady` "New version ready" / "Nouvelle version prête".

- [ ] **Step 1: Write the failing tests** (vitest + jsdom, as `validate.test.ts`):

```ts
it("clip_change_message_lists_requests_and_note", () =>
  expect(clipChangeMessage([{ id: 3, text: "start 3 s earlier" }], "thanks")).toBe("Clip changes: [3] start 3 s earlier; [note] thanks."));
it("review_send_disabled_until_something_is_written", ...)
it("review_send_releases_videos", ...)        // after clicking send, every video has no src attribute, then send called with the message
it("review_videos_are_cache_busted", ...)     // video.src contains "?v="
it("resume_hides_clips_choice_without_clips", ...) // showResume(root, {moments: 3, clips: 0}) → 2 buttons; pick("moments") on click
```

and in `main.test.ts`: `it("reviewing_phase_shows_review_screen")`, `it("finished_shows_done_with_clip_files")`.

- [ ] **Step 2: Run** — `cd app && npx vitest run` → new tests FAIL.
- [ ] **Step 3: Implement** the two screens, api additions, main wiring, i18n keys, minimal CSS (reuse `.moment` card styles).
- [ ] **Step 4: Run** — `npx vitest run` and `npx tsc --noEmit` → PASS.
- [ ] **Step 5: Commit** — `feat(app): resume choice and clip review screens`

---

### Task 8: Demo environment

**Files:**
- Modify: `app/src/demo/backend.ts`, `app/src/demo/bar.ts`, `app/src/demo/backend.test.ts`

**Interfaces:**
- Consumes: Task 6/7 events and `resumeJob`; `DemoData.clips` (already the rendered demo files).
- Produces: scenarios `"resume"` (after Preparing emit `resume` `{moments: n, clips: n}` and rest `Choosing`) and `"review"` (after confirm: emit `clips` and rest `Reviewing` instead of `done`; a `sendMessage` starting with `Clip changes:` plays Editing → Rendering → `say` "Clip 1 now starts 3 s earlier." → `clips` → `Reviewing`). `"done"` scenario keeps ending on the done screen through "Finished".

- [ ] **Step 1: Write the failing tests** — `it("review_round_returns_to_reviewing")`, `it("resume_scenario_rests_on_choosing")`, `it("resume_clips_goes_to_review")` in `backend.test.ts`.
- [ ] **Step 2: Run** — `npx vitest run src/demo` → FAIL.
- [ ] **Step 3: Implement** the scenarios and their labels in the dev bar.
- [ ] **Step 4: Run** — `npx vitest run` → PASS; then `npm run demo`, walk resume → review → send a round → Finished, screenshot each screen.
- [ ] **Step 5: Commit** — `feat(demo): resume and clip review scenarios`

---

### Task 9: Documentation

**Files:**
- Modify: `docs/2026-10-21-clip-factory-design.md` (§7 flow: step after delivery; §8 new "Step 9 — Clip review" summarising spec §5–6 with the date 2026-10-27), `docs/2026-10-23-gui-app-design.md` (screens: resume choice, review screen), `docs/USAGE.md` (how to review and fix clips, where old versions go), `CLAUDE.md` (factory command list gains `clips|retire|retitle|cliptime|diff|prune-subs`).

- [ ] **Step 1: Edit the four files** — short additions, linking the spec; English.
- [ ] **Step 2: Run the whole suite** — `uv run pytest -q -m "not realvod"`, `cd app && npx vitest run`, `cd app/src-tauri && cargo test` → all PASS.
- [ ] **Step 3: Commit** — `docs: clip review in the specs, usage and CLAUDE.md`

---

### Task 10: Real-VOD acceptance (spec §10)

- [ ] **Step 1:** Build/run the app (`run` skill) on a VOD rendered with 0.2.0. Choose "Review the finished clips" (legacy record rebuilt), ask on one clip "start 3 s earlier" and move one zoom, on another fix one subtitle word; send one round.
- [ ] **Step 2: Check:** exactly those two clips re-rendered (`previous/` holds their `.v1`); `factory diff` for each lists only the asked changes; first span start moved by 3.00 s (±1 frame, 1/30 s); Claude's reply names each change with numbers.
- [ ] **Step 3:** Report the result to the streamer with the evidence; fix anything that fails before opening the PR.
