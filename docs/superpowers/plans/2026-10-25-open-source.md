# Open-sourcing VOD to Clips Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Publish VOD to Clips as a public MIT repo (`LezardSC/vod-to-clips`, one clean commit) that works for any French- or English-speaking streamer, with an unsigned installer release.

**Architecture:** All work happens in the private archive repo (`LezardSC/vod-to-clips-archive`, already renamed) on a `0.2.0` release branch, through topic-branch PRs. The language setting (`FACTORY_LANG` / `--lang`) becomes the stream's language too: `prepare` records it in the work dir, and every later step (retranscribe, censoring, agents) reads the VOD's recorded language, not the current setting. Real stream captures move to a private fixtures repo that the tests skip without. Last, the `0.2.0` tree is exported into a single commit pushed to the empty private `LezardSC/vod-to-clips`, scanned, then made public and tagged.

**Tech Stack:** Python 3.12 (uv, pytest, faster-whisper), Tauri 2 (Rust + TypeScript/Vite, vitest), GitHub Actions, `gh` (WSL only: `wsl.exe -e bash -lc 'gh ... > /tmp/x 2>&1; cat /tmp/x'`).

**Spec:** `docs/superpowers/specs/2026-10-24-open-source-design.md`

## Global Constraints

- Nothing goes public before the cleaning is done and checked (spec "Constraints").
- No real viewer username or chat message, no real stream capture, not the owner's personal email anywhere in the public repo, history included.
- "LezardSC" is allowed only as the owner's identity: copyright line, noreply address `117669219+LezardSC@users.noreply.github.com`, GitHub repo URL.
- No paid services; no Opus in the runtime flow; deps only in the uv venv.
- Specs and agent prompts in English; user-facing text English by default, French when the language setting is French.
- The owner's flow (French, their channel, WSL) keeps working throughout.
- Languages: French and English only (`"fr"`, `"en"`); `"en"` is the default.
- Git: never commit on `main`; topic branch → PR `--base 0.2.0`. Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. PR bodies end with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- Tests: `uv run pytest -q -m "not realvod"` (offline), `npm test` and `cargo test` in `app/` / `app/src-tauri/`.

## Review Focus

1. **Work dirs prepared before this change** have no recorded language → `WorkDir.language()` returns `"fr"` (every existing cache is the owner's French). Test in Task 2.
2. **Language changed between prepare and render** (the user flips the setting mid-VOD) → censoring, retranscribe and the agents use the VOD's recorded language, not `FACTORY_LANG`. Tests in Tasks 2 and 3.
3. **Chat JSON with no `streamer` block** (older TwitchDownloader output, or a hand-made file) → loads fine, no message flagged as the streamer. Test in Task 1.
4. **Contributor / CI without the private fixtures** → layout tests are *skipped* with a reason naming the fixtures repo, never collected as errors. Test by running the suite with the env var pointing nowhere (Task 1).
5. **English censor list over-matching** innocent words containing a flagged stem (`therapist`, `grape`, `scrape`) → not censored (whole-word match). Test in Task 3.

---

### Task 0: Release branch

- [ ] **Step 1:** `git fetch origin && git switch -c 0.2.0 origin/main`, commit this plan there (it was written on `main`, uncommitted), `git push -u origin 0.2.0` (remote already points at `vod-to-clips-archive`).
- [ ] **Step 2:** Create the private fixtures repo and fill it from the archive (nothing in this repo changes yet):
  ```bash
  wsl.exe -e bash -lc 'gh repo create LezardSC/vod-to-clips-fixtures --private > /tmp/x 2>&1; cat /tmp/x'
  git clone git@github.com:LezardSC/vod-to-clips-fixtures.git ../vod-to-clips-fixtures
  cp -r tests/fixtures/frames ../vod-to-clips-fixtures/frames
  cp tests/fixtures/chat_sample.json ../vod-to-clips-fixtures/chat_sample_real.json   # kept for reference only
  ```
  Add a 3-line `README.md` there ("Private test fixtures for vod-to-clips: real stream captures. Clone next to the project, or set `VOD_TO_CLIPS_FIXTURES`."), commit with the noreply address, push.

### Task 1: Fixtures out of the tree, streamer from the chat file

**Files:**
- Modify: `tests/conftest.py`, `tests/test_layout.py:1-10`, `factory/chat.py:101-121`, `factory/config.py:22`, `tests/test_chat.py`, `tests/test_config.py`, `tests/test_timeline.py`, `tests/test_demo.py`, `tests/test_paths.py` (owner-specific strings only)
- Replace: `tests/fixtures/chat_sample.json` (made-up)
- Delete: `tests/fixtures/frames/` (41 files)

**Interfaces:**
- Produces: `conftest.PRIVATE_FIXTURES: Path` and `conftest.needs_private_fixtures` (a `pytest.mark.skipif`).
- Produces: `load_chat(raw, offset, duration=None)` unchanged signature; `is_streamer` now means `name == data["streamer"]["login"].lower()`.
- `config.STREAMER_ACCOUNT` is removed.

- [ ] **Step 1: Failing tests in `tests/test_chat.py`**

```python
def test_streamer_comes_from_the_chat_file(tmp_path):
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    login = data["streamer"]["login"]
    msgs = load_chat(SAMPLE, offset=0.0)
    assert any(m.is_streamer for m in msgs)
    assert all(m.is_streamer == (m.user == login) for m in msgs)
    data["streamer"]["login"] = "someone_else"
    other = tmp_path / "c.json"; other.write_text(json.dumps(data), encoding="utf-8")
    assert not any(m.is_streamer for m in load_chat(other, offset=0.0))


def test_chat_without_streamer_block_loads(tmp_path):
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    del data["streamer"]
    p = tmp_path / "c.json"; p.write_text(json.dumps(data), encoding="utf-8")
    msgs = load_chat(p, offset=0.0)
    assert msgs and not any(m.is_streamer for m in msgs)
```
Delete `test_streamer_flag_and_emote_fragments`'s owner-login assertion (keep its emote/color assertions). In `test_parse_vod_id` use the id `1234567890` and `https://www.twitch.tv/somestreamer`.

- [ ] **Step 2:** Run `uv run pytest -q tests/test_chat.py` → the two new tests FAIL.
- [ ] **Step 3: Write the made-up `tests/fixtures/chat_sample.json`.** Same TwitchDownloader shape (`streamer`, `video`, `comments`, `embeddedData`). `streamer`: `{"name": "DemoStreamer", "login": "demostreamer", "id": 1}`; `video.id` `"1234567890"`, invented title, `length` ≥ 300. ~40 comments with invented names (e.g. `pixelfan42`, `chatonmignon`), invented French/English messages, keeping what the tests use: at least one `wizebot` bot message, ≥ 3 `demostreamer` messages, a message with first-party emote fragment `emoticon_id "555555585"` and a `user_color` `#…`, a `vip/1` badge, laughs (`mdr`, `lol`, `ptdr`, `KEKW`), a burst of ≥ 6 messages within 10 s, messages before and after t = 60 s. `embeddedData`: copy the **image entries only** (first-party emotes incl. `555555585`, third-party emote, `twitchBadges` incl. `vip`) from the old file — they are Twitch/BTTV assets, not viewer data; drop any field naming a user. No field from the old `comments` may survive (ids: fresh UUIDs; no `bio`/`logo`/`_id` copied).
- [ ] **Step 4:** In `load_chat`, read `streamer = ((data.get("streamer") or {}).get("login") or "").lower()` and set `is_streamer=bool(streamer) and name == streamer`. Remove `STREAMER_ACCOUNT` from `config.py` and fix any test referring to it.
- [ ] **Step 5: Private fixtures in `tests/conftest.py`**

```python
PRIVATE_FIXTURES = Path(os.environ.get("VOD_TO_CLIPS_FIXTURES") or (Path(__file__).resolve().parents[2] / "vod-to-clips-fixtures"))
needs_private_fixtures = pytest.mark.skipif(
    not (PRIVATE_FIXTURES / "frames").is_dir(),
    reason="real stream captures live in the private vod-to-clips-fixtures repo (clone it next to the project or set VOD_TO_CLIPS_FIXTURES)")
```
In `tests/test_layout.py`: `pytestmark = needs_private_fixtures` and `FR = PRIVATE_FIXTURES / "frames"` (every test there loads frames). `git rm -r tests/fixtures/frames`.
- [ ] **Step 6:** Replace remaining owner strings in tests (the owner's channel, the old VOD and channel ids, the owner's paths) with neutral ones (`demostreamer`, `1234567890`, `/mnt/c/vods`, `/home/x`).
- [ ] **Step 7: Verify**
  - `uv run pytest -q -m "not realvod"` → all pass, layout tests run (fixtures cloned next door).
  - `VOD_TO_CLIPS_FIXTURES=/nonexistent uv run pytest -q -m "not realvod" tests/test_layout.py -rs` → all SKIPPED with the reason above, 0 errors.
- [ ] **Step 8:** Commit on `chore/private-fixtures`, PR into `0.2.0`.

### Task 2: The VOD's language is recorded and drives transcription

**Files:**
- Modify: `factory/paths.py` (WorkDir), `factory/prepare.py:110-114`, `factory/transcribe.py:106,119,155-156`, `factory/cli.py:79-84,239-250`, `factory/lang.py` (docstring)
- Test: `tests/test_cli_prepare.py`, `tests/test_paths.py`, `tests/test_cli_errors.py` (or wherever retranscribe is tested)

**Interfaces:**
- Produces: `WorkDir.language(self) -> str` — `self.meta("transcribe").get("language", "fr")`; `"fr"` for caches made before this change.
- Produces: transcribe step meta gains `"language": lang()`.
- Produces: `transcribe(wav, out, model="large-v3", language="en")` and `retranscribe_window(..., language="en")` — defaults become `"en"`; callers always pass it.
- Produces: `factory prepare` prints the machine-read line `Clip language: <fr|en>` (never translated) just before `Work dir: …`.

- [ ] **Step 1: Failing tests**
  - `test_prepare_records_the_language` — with `FACTORY_LANG=fr`, the faked `transcribe` receives `language="fr"`, `wd.meta("transcribe")["language"] == "fr"`, stdout contains `Clip language: fr`; same with `en`. Update `_fake` / `spy` in `test_cli_prepare.py` to accept `language` without default `"fr"`.
  - `test_cached_vod_keeps_its_language` — prepare with `FACTORY_LANG=fr`, then run `prepare` again with `FACTORY_LANG=en` (no `--force`) → transcribe not called again and stdout says `Clip language: fr`.
  - `test_old_work_dir_language_is_french` — `wd.mark_done("transcribe", source="mix")` → `wd.language() == "fr"`.
  - `test_retranscribe_uses_the_vod_language` — monkeypatch `factory.cli.retranscribe_window` with a spy; work dir marked `language="fr"`, `FACTORY_LANG=en` → spy got `language="fr"`.
- [ ] **Step 2:** Run them → FAIL.
- [ ] **Step 3:** Implement: `_step_transcribe` passes `language=lang()` and returns it in the meta; `WorkDir.language()`; `_cmd_prepare` prints `Clip language: {wd.language()}`; `_cmd_retranscribe` passes `language=wd.language()`; `_cuda_works` probe passes `language="en"` (language is irrelevant there). Update `factory/lang.py`'s docstring: the setting is also the stream's language for new VODs; a prepared VOD keeps the language it was transcribed in (`WorkDir.language()`).
- [ ] **Step 4:** `uv run pytest -q -m "not realvod"` → PASS.
- [ ] **Step 5:** Commit on `feat/stream-language`, PR into `0.2.0` (Tasks 2–5 may share this branch/PR).

### Task 3: Censoring by language

**Files:**
- Modify: `factory/config.py:66-73`, `factory/subtitles.py:18,85-115,162-175`, `factory/render.py:230`, `factory/cli.py:95`
- Test: `tests/test_subtitles.py`

**Interfaces:**
- Consumes: `WorkDir.language()` (Task 2).
- Produces: `config.CENSOR_PATTERNS: dict[str, list[str]]` with keys `"fr"`, `"en"`; `apply_edits(words, edits, language: str)`, `build_ass(..., language: str)`, `write_ass(..., language: str)` — `language` is required (keyword after existing params). Callers pass `wd.language()`.

- [ ] **Step 1: Failing tests**
```python
@pytest.mark.parametrize("lang,word,censored", [
    ("fr", "violer", True), ("fr", "rape", False),
    ("en", "rape", True), ("en", "raped", True), ("en", "suicidal", True), ("en", "nazis", True),
    ("en", "porn", True), ("en", "cocaine", True), ("en", "pedophile", True),
    ("en", "therapist", False), ("en", "grape", False), ("en", "scrape", False), ("en", "violer", False),
])
def test_automatic_censor_follows_the_vod_language(lang, word, censored):
    out = apply_edits([Word(1.0, 1.2, f" {word}", 0.9)], None, lang)
    assert (out[0].text.strip() != word) == censored
```
(Adapt the `Word` constructor to `factory.transcript.Word`'s real fields.) Plus a render-level test: work dir with `language="en"` recorded, `FACTORY_LANG=fr`, a transcript word `rape` → the written `.ass` contains `r***`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** `CENSOR_PATTERNS = {"fr": [<existing list>], "en": [r"rap(e|ed|es|ing|ist|ists)", r"suicid\w*", r"pa?edo\w*", r"nazi\w*", r"porno?\w*", r"terroris\w*", r"cocaine"]}`; in `subtitles.py` replace `_CENSOR` with an `lru_cache`d `_censor_re(language: str) -> re.Pattern` (fullmatch semantics unchanged), thread `language` through `_sensitive` / `apply_edits` / `build_ass` / `write_ass`, pass `wd.language()` from `render.py` and `cli._subs_problems`.
- [ ] **Step 4:** `uv run pytest -q -m "not realvod"` → PASS.
- [ ] **Step 5:** Commit.

### Task 4: Agents and skill for any streamer, in the VOD's language

**Files:**
- Modify: `.claude/skills/clips/SKILL.md`, `.claude/agents/clip-selector.md`, `clip-editor.md`, `subtitle-checker.md`, `layout-checker.md:19`
- Test: `tests/test_skill.py` (extend), new `tests/test_agents.py`

**Interfaces:**
- Consumes: the `Clip language: <fr|en>` line printed by `factory prepare` (Task 2).
- Produces: every dispatch of `clip-selector`, `clip-editor`, `subtitle-checker` includes `clip language: <fr|en>`; each of those prompts has an Input line "the clip language (`fr` or `en`): the language the streamer speaks; everything you write for viewers is in it".

- [ ] **Step 1: Failing tests (`tests/test_agents.py`)**
```python
AGENTS = Path(__file__).parents[1] / ".claude" / "agents"

def test_no_channel_name_in_prompts():
    for p in [*AGENTS.glob("*.md"), SKILL_PATH]:
        assert owner not in p.read_text(encoding="utf-8").lower(), p  # owner: the LICENSE holder

@pytest.mark.parametrize("name", ["clip-selector", "clip-editor", "subtitle-checker"])
def test_viewer_text_follows_the_clip_language(name):
    text = (AGENTS / f"{name}.md").read_text(encoding="utf-8")
    assert "clip language" in text
    assert "**French**" not in text and "— French," not in text  # no hard-coded output language

def test_subtitle_checker_has_rules_for_both_languages():
    text = (AGENTS / "subtitle-checker.md").read_text(encoding="utf-8")
    assert "### French" in text and "### English" in text
```
In `tests/test_skill.py`: `test_skill_passes_the_clip_language` — SKILL mentions `Clip language:` and `clip language` in the dispatch instructions of all three agents; and the old sentence "stay in the language of the VOD, which the agents handle" is gone.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3: Rewrite the prompts** (English, minimal diff otherwise):
  - `clip-selector.md`: "a Twitch streamer" (no account); formats listed as examples of any stream (just chatting, gaming, reacts, watch parties, IRL…), none assumed as the main one; moment types unchanged but described for any stream; `summary`, `hook`, `excerpt` in the clip language.
  - `clip-editor.md`: "a Twitch streamer's VODs"; `hook`, `post_title`, `post_description` in the clip language; hashtags fitting that language's audience.
  - `subtitle-checker.md`: description "Proofreads the subtitles of each clip…"; Rule 1 "the subtitles must make sense" with the general method, then `### French` (the current examples and slang trap) and `### English` (Whisper mishearings like "for all intensive purposes" → leave only if the streamer clearly said it; homophones `their/there`, `your/you're` only when the meaning is clear; do not "fix" slang/streamer lingo: "pog", "no cap", "rizz", "bussin", "W/L", "gg", "sus"; spoken English — "gonna", "y'know", repeats — is not an error); Rule 2 general categories, then `### French` (current examples, ordinary swearing stays) and `### English` (flag: rape, suicide/self-harm/"kys", pedo terms, porn terms, hard drugs, terrorism, nazism, slurs; stays: "fuck", "shit", "damn", game/cartoon deaths); note that `CENSOR_PATTERNS` has a list per language.
  - `layout-checker.md:19`: keep `watch party` as one example among others (no change needed unless the test flags it).
  - `SKILL.md`: after `prepare`, read the `Clip language:` line; pass `clip language: <code>` to the three agents; replace the "clips stay in the language of the VOD" sentence with: the clips are written in the clip language recorded at prepare (the language setting when the VOD was first prepared), which can differ from the user's language; never translate them. Note for the terminal: the owner (French streams) must give `--lang fr` for a new VOD, or the VOD is transcribed in English.
- [ ] **Step 4:** `uv run pytest -q -m "not realvod"` → PASS.
- [ ] **Step 5:** Commit.

### Task 5: App — language note, header comment, no owner paths

**Files:**
- Modify: `app/src/i18n.ts`, `app/src/main.ts` (and the pick-VOD screen in `app/src/screens/` that shows the language control), `app/src/i18n.test.ts`, `app/src-tauri/src/lang.rs:1-5`, `app/src-tauri/src/pipeline.rs:926`
- Demo: check `app/src/demo` still runs (`npm run demo` screens unchanged except the note).

**Interfaces:**
- Produces: i18n key `languageNote` in both dictionaries.

- [ ] **Step 1: Failing test (`i18n.test.ts`):** `languageNote` exists in `fr` and `en`, both non-empty, and the English one contains "transcribed".
- [ ] **Step 2:** `npm test` → FAIL.
- [ ] **Step 3:** Add the copy, shown as a small line next to / under the language control (visible whenever the control is enabled, i.e. between jobs):
  - en: `Also the language of your streams: new VODs are transcribed and their clips written in it. A VOD already prepared keeps its language.`
  - fr: `C'est aussi la langue de tes streams : les nouvelles VODs sont transcrites et leurs clips écrits dans cette langue. Une VOD déjà préparée garde la sienne.`
  Rewrite `lang.rs`'s header: the setting is the language of the app's messages **and** of the streamer's VODs (transcription, clip text) for VODs prepared from now on; protocol strings stay English. In `pipeline.rs:926` replace `/mnt/d/Mes VODs/été 2026.mp4` by `/mnt/c/vods/été 2026.mp4` (keep the space and accent: that's what the test exercises).
- [ ] **Step 4:** `npm test` and `cargo test` (in `app/src-tauri`) → PASS.
- [ ] **Step 5:** Commit.

### Task 6: License, READMEs, docs scrub, versions, CI

**Files:**
- Create: `LICENSE`, `README.fr.md`, `.github/workflows/tests.yml`
- Modify: `README.md`, `CLAUDE.md:8`, `pyproject.toml` (version), `app/package.json`, `app/package-lock.json`, `app/src-tauri/Cargo.toml`, `app/src-tauri/Cargo.lock` (own crate only), `app/src-tauri/tauri.conf.json`, every doc hit of the scrub below
- Delete: `app/README.md` (folded in)

- [ ] **Step 1: LICENSE** — standard MIT text, `Copyright (c) 2026 LezardSC`.
- [ ] **Step 2: READMEs.** `README.md` (English) links to `README.fr.md` at the top and vice versa; same content, the French one tutoyant like the app. Keep the existing screenshots and sections, add/merge: requirements (Windows 11, a Claude subscription with Claude Code), install, **Smart App Control** (blocks the unsigned installer; Windows Security → App & browser control → Smart App Control settings → Off; it stops blocking unknown apps in general, and on some Windows versions cannot be turned back on without reinstalling Windows; your call), use, **language** (the setting is also the stream's language; applies to the next VOD), **privacy** (transcripts, chat and screenshots go to Anthropic through your own Claude Code — link https://www.anthropic.com/legal/privacy; tools and models are downloaded from GitHub, Hugging Face and PyPI; nothing else leaves the PC), **uninstall** (Windows "Apps" uninstaller, then delete the app's local data folder `%LOCALAPPDATA%\<app identifier from tauri.conf.json>` and, if wanted, the clips folder), build from source and tests (from `app/README.md` + CLAUDE.md; mention the private fixtures skip), **adding a language** (where: `factory/lang.py` `tr`, `factory/config.py` `CENSOR_PATTERNS`, `subtitle-checker.md` rules, `app/src/i18n.ts`, `app/src-tauri/src/lang.rs`, the moment-type labels in `factory/page.py`), license. Verify the local-data folder name against `setup.rs` before writing it.
- [ ] **Step 3: Scrub.** Grep the tree for the owner's channel, Windows username, personal email, `/mnt/d`, the old VOD and channel ids and Claude session URLs, and fix every hit except: the copyright line, the noreply address, `github.com/LezardSC/vod-to-clips` URLs, and the spec's own mention of what to scan for (rewrite that list generically: "the owner's personal email, Windows username, channel and VOD ids"). `CLAUDE.md:8` output becomes `~/Videos/clips/<date>/` on Windows, `FACTORY_CLIPS` to override. Docs: replace the owner's TwitchDownloader path in `docs/2026-10-21-clip-factory-design.md:59` by `<path to>/TwitchDownloaderCLI.exe`; "LezardSC" channel mentions → "the streamer"; remove the `Claude-Session:` URL in `docs/superpowers/plans/2026-10-23-gui-app.md:23`. Also update `CLAUDE.md`: fixtures line (private repo, `VOD_TO_CLIPS_FIXTURES`) and the language rule.
- [ ] **Step 4: Versions** — `0.2.0` in `pyproject.toml`, `app/package.json` (+ `npm install --package-lock-only`), `Cargo.toml` (+ `cargo update -p <app crate name> --offline` or let `cargo build` touch only the app's own entry; check `git diff app/src-tauri/Cargo.lock` shows one version line), `tauri.conf.json`.
- [ ] **Step 5: CI** — `.github/workflows/tests.yml` on `push` and `pull_request`, `windows-latest` (Windows fonts are needed by the renderer). Jobs: python (`astral-sh/setup-uv`, ffmpeg via `choco install ffmpeg -y`, fetch YuNet pinned by sha256 as in `installer.yml`, `uv sync`, `uv run pytest -q -m "not realvod and not slow and not gpu"`), app (`npm ci && npm test` in `app/`, `cargo test` in `app/src-tauri` with `Swatinem/rust-cache`). The installer workflow's release-notes step is unchanged.
- [ ] **Step 6: Verify** — full local suites pass; push the branch and check the `tests` workflow is green on the archive repo (`gh run list -w tests`). Fix until green.
- [ ] **Step 7:** Commit on `docs/open-source`, PR into `0.2.0`; merge after review.

### Task 7: Publish

Only after Tasks 1–6 are merged into `0.2.0` and the owner has checked the app in French and English (spec "Release" 3, on a build from the `installer` workflow run manually on `0.2.0`).

- [ ] **Step 1: Export the tree** (scratchpad, not the project):
  ```bash
  SP=<scratchpad>/publish; rm -rf "$SP"; mkdir -p "$SP"
  git archive origin/0.2.0 | tar -x -C "$SP"
  ```
- [ ] **Step 2: Private-data scan of `$SP`.** Build the forbidden list locally, never committing it: viewer logins and display names from `../vod-to-clips-fixtures/chat_sample_real.json` (`comments[].commenter.name|display_name`, minus bots), plus their messages, the owner's personal email, Windows username, the old VOD and channel ids, and Claude session URLs. `grep -rniF -f <list> "$SP"` → only the allowed `LezardSC` identity hits (copyright, noreply, repo URL) remain; confirm `find "$SP" -name '*.png' -path '*fixtures*'` is empty and every image in `$SP` is an app icon or a `docs/screenshots/` UI capture (open each).
- [ ] **Step 3: One commit, noreply.**
  ```bash
  cd "$SP" && git init -b main
  git add -A
  git -c user.name=LezardSC -c user.email=117669219+LezardSC@users.noreply.github.com commit -qm "VOD to Clips 0.2.0"
  git log --format='%an <%ae> | %cn <%ce>'   # must show the noreply address twice
  ```
- [ ] **Step 4: Push to the still-private repo** — `git remote add origin git@github.com:LezardSC/vod-to-clips.git && git push -u origin main`. Wait for the `tests` workflow to pass there.
- [ ] **Step 5: Owner confirms, then go public** (ask explicitly; irreversible in practice): `gh repo edit LezardSC/vod-to-clips --visibility public --accept-visibility-change-consequences`, add description + topics (`twitch`, `tiktok`, `clips`, `tauri`, `whisper`).
- [ ] **Step 6: Release** — `git tag v0.2.0 && git push origin v0.2.0`; the `installer` workflow publishes the release. It has no merged PR for its notes, so set them afterwards: `gh release edit v0.2.0 --notes-file <notes.md>` (what the app does, link to the Smart App Control section, unsigned). Download the installer from the release and install it once.
- [ ] **Step 7: Switch the local clone** (histories are unrelated, so no merge) — `git remote rename origin archive && git remote add origin git@github.com:LezardSC/vod-to-clips.git && git fetch origin && git switch -C main origin/main` (untracked `work/`, `models/`, `.venv/` stay), and from here on develop in the public repo (the archive stays private and untouched). Update the `release-branch-workflow` memory accordingly (fixtures repo, public repo).
