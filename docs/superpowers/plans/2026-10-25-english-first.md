# English-first Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make English the project's base language (defaults, internal protocol, code, docs) while French stays fully available through the language setting.

**Architecture:** No new modules. Three existing language switches flip their default to English (`factory/lang.py`, `app/src-tauri/src/lang.rs`, `app/src/i18n.ts`); the machine-read strings shared by Python, Rust, TypeScript and the skill change to English in one task; stray French outside `tr` pairs becomes either a `tr` pair (user sees it) or English (only agents/devs see it); docs get translated last.

**Tech Stack:** Python 3 (uv, pytest), Rust (Tauri, cargo test), TypeScript (Vite, vitest), Markdown prompts.

**Spec:** `docs/superpowers/specs/2026-10-25-english-first-design.md`

## Global Constraints

- Branch `feat/english-first`, PR into `0.1.3` (`gh` via WSL: `wsl.exe -e bash -lc 'gh ...'`).
- No paid services; no Opus in the runtime flow; deps only in the uv venv; specs and agent prompts in English.
- The clips' language does not change: Whisper `language="fr"`, French hooks/titles/subtitles rules in agents stay (open-source spec's job).
- Protocol strings switch outright, no fallback to the old French ones.
- A saved `lang.txt` / stored `lang` keeps being honoured.
- `tr(fr, en)` / `tr_in` / `tr_fmt!` keep their argument order (French first); not reordered in this work.
- Verification commands, all green at the end of every task touching that side:
  - `uv run pytest -q -m "not realvod and not slow"`
  - `npm test` (in `app/`)
  - `cargo test` (in `app/src-tauri/`)

## Review Focus

1. A French user on first launch (French Windows, no `lang.txt`): UI, skill and Python all French — Task 3 test `first_launch_language_is_saved_to_rust`.
2. App with French saved: `start_prompt` contains `--lang fr`, `FACTORY_LANG=fr` — Task 3 test `start_prompt_always_passes_the_language`.
3. Render output parsing with Windows paths containing `:` and spaces (`clip 1: C:\clips\a b.mp4`) — Task 1 test `rendered_clips_from_render_output`.
4. Work dir path with accents and spaces (`Work dir: C:\x\work\été 2026`) — Task 1 test `work_dir_from_prepare_output`.
5. Change round with nothing kept (`Keeping for now: none.`) — Task 1 vitest `changeMessage`.

---

### Task 1: English protocol strings across all sides

All producers and parsers change in this one commit so the protocol is never half-migrated.

| Old | New |
|---|---|
| `garde <ids>` | `keep <ids>` |
| `Changements : [<id>] <req> ; [note] <n>. Garde pour l'instant : <ids>.` (empty: `aucun`) | `Changes: [<id>] <req>; [note] <n>. Keeping for now: <ids>.` (empty: `none`) |
| `Rendu terminé: <files>` | `Render done: <files>` |
| `Rendu échoué: <err> (déjà rendus : <ids>)` | `Render failed: <err> (already rendered: <ids>)` |
| `Dossier de travail : <dir>` | `Work dir: <dir>` |
| `clip <id> : <file>` | `clip <id>: <file>` |

**Files:**
- Modify: `factory/cli.py:83` (`Work dir:`), `factory/cli.py:200` (`clip {i}: ...`)
- Modify: `app/src-tauri/src/pipeline.rs:587-592` (render messages), `:797` (`selection_message`), `:800-815` (`work_dir_from` / `parse_clips`: prefix `Work dir: `, `split_once(": ")`), tests at `:1025,1054,1056,1112,1159,1164,1174,1288,1342`
- Modify: `app/src-tauri/src/claude.rs` tests (`garde 1` → `keep 1`), `app/src-tauri/src/commands.rs:106` doc comment, `app/src-tauri/src/lang.rs:1-5` header (protocol strings are English; drop "stay French")
- Modify: `app/src-tauri/tests/fixtures/fake_factory.cmd:17`, `fake_factory.sh:14` (and their `clip N : ` lines if any)
- Modify: `app/src/screens/validate.ts:36,43`, `app/src/screens/validate.test.ts:48,101,103,124`, `app/src/demo/backend.test.ts:138`
- Modify: `.claude/skills/clips/SKILL.md` lines 10, 59, 76, 77 (new strings; the routing key in line 70/76 becomes "a `subtitles` error")
- Test: `tests/test_lang.py::test_machine_read_output_stays_french_in_english` → rename `test_machine_read_output_is_english_in_french`

**Interfaces:**
- Produces: the six strings above, exactly. `selectionMessage(ids: number[]): string` → `"keep 1, 3, 5"`; `changeMessage(kept, requests, note): string`.

- [ ] **Step 1: Update tests first**
  - `tests/test_lang.py`: set `FACTORY_LANG=fr`, assert last line `startswith("Work dir: ")`.
  - `pipeline.rs`: `selection_message(&[1, 3, 5]) == "keep 1, 3, 5"`; work-dir test input `"VOD of 5 min.\nWork dir: C:\\x\\work\\été 2026\n"` → `Some(PathBuf::from("C:\\x\\work\\été 2026"))`; parse-clips input `"clip 1: C:\\clips\\a b.mp4\nother\nclip 12: /x/c.mp4\n"` → `[(1, "C:\\clips\\a b.mp4"), (12, "/x/c.mp4")]`; render tests assert `starts_with("Render done: ")`, `starts_with("Render failed: ")`, `contains("already rendered: 1")`; claude calls `"keep 1, 3|sess-1"`, `"keep 1|alive"`, `"keep 1|dead"`.
  - `validate.test.ts`: `"keep 1, 3, 5"`; `changeMessage([1, 2], [{ id: 2, text: "camera at the bottom" }], "there is a moment around 2:28:20")` → `"Changes: [2] camera at the bottom; [note] there is a moment around 2:28:20. Keeping for now: 1, 2."`; `changeMessage([], [], "live")` → `"Changes: [note] live. Keeping for now: none."`; the send assertion → `"Changes: [3] camera at the bottom. Keeping for now: 1."`.

- [ ] **Step 2: Run all three suites, verify the new assertions fail** (and only those).

- [ ] **Step 3: Change producers and parsers** listed under Files, plus the fake_factory fixtures and SKILL.md.

- [ ] **Step 4: Run all three suites, verify green.** Then `git grep -nE "Rendu (terminé|échoué)|Dossier de travail|garde |Garde pour|Changements :|déjà rendus| : \{render_clip"` returns nothing outside `docs/`.

- [ ] **Step 5: Commit** `feat: internal protocol strings between app, skill and factory are English`

---

### Task 2: English is the default language (Python, Rust, front-end, skill)

**Files:**
- Modify: `factory/lang.py` (default `en`; `tr` returns `fr` only when `FACTORY_LANG` is `fr`; docstring)
- Modify: `app/src-tauri/src/lang.rs` (`#[default] En`; `current()` returns `Fr` only when the atomic says so — store `1` for `Fr` now; header)
- Modify: `app/src/i18n.ts:108` (`let current: Lang = "en"`)
- Modify: `.claude/skills/clips/SKILL.md` (talk English by default, French with `--lang fr`; every `factory` command run with `FACTORY_LANG=<lang>` in the environment when `--lang fr`; replace "(French)" / "in French" mentions of what to tell the user with "in the user's language"; example user requests in English with a note that the user may write in either language; `argument-hint` in English: `<VOD path> [Twitch link] [offset s] [--gui] [--lang fr|en]`)
- Test: `tests/test_lang.py`, `lang.rs` tests, `app/src/i18n.test.ts`

**Interfaces:**
- Produces: `lang() -> "en" | "fr"` (default `"en"`); Rust `Lang::default() == Lang::En`, `lang::current() == Lang::En` before any `set_current`.

- [ ] **Step 1: Write failing tests**
  - `test_default_language_is_english`: no `FACTORY_LANG` → `tr("bonjour", "hello") == "hello"`.
  - Parametrize `test_factory_lang_selects_the_text` with `("en","hello"), ("EN","hello"), ("fr","bonjour"), ("FR","bonjour"), ("de","hello")`.
  - `lang.rs`: `default_language_is_english`: `assert_eq!(Lang::default(), Lang::En); assert_eq!(current(), Lang::En);` (run before any `set_current` in that test; if test ordering makes `current()` flaky, assert only `Lang::default()` and cover `current()` through `set_current(Lang::Fr)` then `set_current(Lang::En)`).
  - `i18n.test.ts`: fresh module import → `getLang() === "en"`.

- [ ] **Step 2: Run, verify they fail.**

- [ ] **Step 3: Flip the three defaults and update SKILL.md.**

- [ ] **Step 4: Fix every existing test that relied on the French default** by setting the language explicitly (`monkeypatch.setenv("FACTORY_LANG", "fr")` where the test checks French text, otherwise switch the expectation to the English text). Run all three suites green.

- [ ] **Step 5: Commit** `feat: English is the default language; French is a setting`

---

### Task 3: The app always tells Rust and the skill which language is in use

**Files:**
- Modify: `app/src/main.ts:158-159` (after `setLang(...)` on startup, when nothing was stored, call `void api.setLang(detected)` so Rust and `lang.txt` get it)
- Modify: `app/src-tauri/src/pipeline.rs:755-763` (`start_prompt` appends ` --lang fr` or ` --lang en`)
- Test: `app/src/main.test.ts`, `pipeline.rs` tests (existing `:1326` expectation `--gui --lang en|` stays; add the French one)

**Interfaces:**
- Consumes: `api.getLang(): Promise<string | null>`, `api.setLang(lang: string): Promise<void>` (`app/src/api.ts`).

- [ ] **Step 1: Write failing tests**
  - `main.test.ts` `first_launch_language_is_saved_to_rust`: with `api.getLang` resolving `null` and `navigator.language = "fr-FR"`, after startup `api.setLang` was called with `"fr"`; with stored `"en"`, `api.setLang` is not called on startup.
  - `pipeline.rs` `start_prompt_always_passes_the_language`: `start_prompt("v.mp4", None, Lang::Fr) == "/clips \"v.mp4\" --gui --lang fr"`, same with `Lang::En` → `--lang en`, with a link → `/clips "v.mp4" <link> --gui --lang fr`.

- [ ] **Step 2: Run, verify they fail.**

- [ ] **Step 3: Implement both changes.**

- [ ] **Step 4: Run `npm test` and `cargo test`, verify green.**

- [ ] **Step 5: Commit** `fix(app): first-launch language reaches Rust, skill always gets --lang`

---

### Task 4: French-only user-facing text becomes `tr` pairs

Rule (spec, designer's calls): text a user sees → `tr` pair (French unchanged, new English side); text only agents or developers see → English only.

**Files (user-facing → `tr` pair):**
- `app/src-tauri/src/claude.rs:135` (`"Claude Code stopped ({code}) without an answer."`), `:174` doc + the `"Annulé."` error → `tr("Annulé.", "Cancelled.")`
- `app/src-tauri/src/stream.rs:121` (`"Claude stopped without explanation."`)
- `factory/page.py:184-185` offset notice (`"This file is offset by {x} from the Twitch live: each moment gives the file time and the live time. To suggest another moment, say which one you mean."`), `:88` the `« »` around the hook → `tr` pair with `"…"` in English
- Any further French-only string found by the Step 1 scan that reaches the UI, the validation page or CLI stdout/stderr for a human.

**Files (agent/dev-only → English):**
- `factory/checks.py:8,20-21,38-39` (e.g. `"recipe {id}: zoom impossible, the layout is \"content only\" (no camera); remove the zooms or fix the layout"`, `"{what}: {a}-{b} s is outside the VOD (duration {d} s). Times are local-file seconds; a live time must be converted with the chat offset."`, `"recipe {id}: popup, unknown chat message {cid} (valid ids: field \"id\" of chat.json)"`)
- `factory/subtitles.py:96` (`"subtitles: no word starts at {at:.2f} s"`), `factory/cli.py:92` (`"subtitles {id}: unknown moment"`)
- `factory/demo.py:45` post description, `app/src/demo/backend.ts` labels/messages/`NO_SNAPSHOT`, `app/src/demo/bar.ts:24` (`"DEMO"`) — dev tool, English only.
- `factory/config.py` French censor regexes stay (they are French data).

- [ ] **Step 1: Scan.** Run `git grep -nE "[éèàùçêôîâ«»œ]|\b(le|la|les|des|une|pas|est|sont|du|aucun|recette|moment\(s\))\b" -- factory app/src app/src-tauri/src` and classify every hit not already inside a `tr`/`tr_fmt!`/`tr_in` pair or the `fr` table of `i18n.ts`: user-facing / agent-or-dev / data (test inputs, French speech, censor list, paths like `été 2026`). Leave data alone.

- [ ] **Step 2: Write failing tests** for the user-facing ones that have a natural seam: `tests/test_page.py` — with `FACTORY_LANG=en` and an offset, the page contains `"offset by"` and no `"décalé"`; with `fr`, contains `"décalé"`. `tests/test_*` for checks: `recipe_problems` English text (`"is outside the VOD"`, `"zoom impossible"`, `"unknown chat message"`) regardless of `FACTORY_LANG`. `stream.rs`/`claude.rs`: existing tests asserting the French text now `set_current(Lang::Fr)` first, plus one English assertion each.

- [ ] **Step 3: Run, verify they fail.**

- [ ] **Step 4: Implement.** Extend the front-end guard idea to the demo folder: add `demo/*.ts` (non-test) to `no_screen_hardcodes_accented_text` in `app/src/i18n.test.ts`.

- [ ] **Step 5: All three suites green; commit** `feat: user-facing text is translated, agent-facing text is English`

---

### Task 5: English comments, identifiers and test strings

**Files:** every hit of the Task 4 scan classified as a comment, doc comment, identifier, or test-only string that is not testing French mode (e.g. `pipeline.rs:46,52` comments with `« reconnecte-toi »`, test fixtures `stream_turn2.jsonl` / `stream_*.jsonl` assistant texts, `claude.rs:287,291` test messages, `progress.test.ts`, `validate.test.ts:87-168` free-text inputs, `stream.rs:196,214` test texts, `factory/subtitles.py:62` docstring examples may stay — they describe French Whisper tokens). Rename `TYPE_FR` only if renaming reads better next to `TYPE_EN` (leave it otherwise).

- [ ] **Step 1: Translate.** Test strings that pass through the system unchanged (what Claude "says", what the user types) become English; tests asserting French UI text keep French and set the language to French explicitly.

- [ ] **Step 2: Three suites green.** Re-run the Task 4 scan: every remaining hit is a `tr` French side, the `fr` table, French-mode test, or data.

- [ ] **Step 3: Commit** `chore: English comments and test strings`

---

### Task 6: Docs in English, open-source spec updated

**Files:**
- Modify: `CLAUDE.md` constraint → `user-facing text in English by default, French when the language setting is French`
- Translate: `docs/USAGE.md`, `app/README.md` (title "Clip Factory — install", keep content), French prose in `docs/2026-10-21-clip-factory-design.md`, `docs/windows-spike.md`, `docs/superpowers/plans/2026-10-23-gui-app.md`, `docs/superpowers/plans/2026-10-25-test-environment.md`, `docs/superpowers/specs/2026-10-25-test-environment-design.md`. Quoted French streamer speech illustrating French-mode behavior may stay. Update every mention of the old protocol strings to the new ones.
- Modify: `.claude/agents/*.md` — the example user adjustment in `clip-editor.md:12` ("in French, e.g. …") becomes "in the user's language, e.g. \"start 3 ten seconds earlier\""; French requirements for clip text (`post_title — French`) stay (clip language, non-goal).
- Modify: `docs/superpowers/specs/2026-10-24-open-source-design.md` (commit it as part of this task): in Findings or Decisions add "English is already the default language and internal protocol (see `2026-10-25-english-first-design.md`)"; section 5's `CLAUDE.md` bullet → "already done by the English-first work"; section 4's first bullet notes the default is English.
- Modify: `docs/superpowers/specs/2026-10-25-english-first-design.md` status → `done`.

- [ ] **Step 1: Translate and edit.**
- [ ] **Step 2: Check.** `git grep -nE "[éèàùçêô]" -- '*.md'` hits only quoted French examples, French clip-language rules, or censor words. `git grep -n "garde\|Rendu\|Dossier de travail" -- docs CLAUDE.md .claude` returns nothing.
- [ ] **Step 3: Commit** `docs: English-first docs, open-source spec notes it is done`

---

### Task 7: Final verification and PR

- [ ] **Step 1:** All three suites green. Manual check: `FACTORY_LANG=fr uv run python -m factory prepare --help`-level command prints French; without it, English.
- [ ] **Step 2:** `npm run demo` in `app/`: UI English on an English OS / stored `en`, switch to French in settings → French; dev bar says `DEMO`.
- [ ] **Step 3:** Push and open the PR into `0.1.3`.
