# English-first — design

Date: 2026-10-25. Status: done (2026-10-25). Built on branch `feat/english-first` from `0.1.3` (which includes the test environment), PR into `0.1.3`.

## Intent

The project is about to go public (see `2026-10-24-open-source-design.md`). The owner is French and wants French streamers to use it, but a public repo is easier to approach when it is English first. So English becomes the project's base language: code, docs, agent prompts, internal protocol strings, CLI output and the app's default. French stays fully supported, as a setting.

Success: someone reading the repo or running the tool with no language setting sees only English; someone who picks French gets the same experience in French as today.

## Goals

1. **English is the default everywhere** when no language is chosen:
   - Python: `FACTORY_LANG` defaults to `en` (`factory/lang.py`).
   - Rust: `Lang` defaults to `En` (`app/src-tauri/src/lang.rs`, `#[default]` and `current()`'s fallback).
   - Front-end: the initial `current` in `app/src/i18n.ts` is `"en"`.
   - Skill: `/clips` talks English unless `--lang fr` is given. The app passes `--lang fr` explicitly when French is set (today `pipeline.rs` only appends `--lang en` and relies on French being the default; this flips).
2. **Internal protocol strings become English.** They are machine-read between the app, the skill and the Python CLI, never shown to the user, and stay the same whatever the language:
   - `garde <ids>` → `keep <ids>`
   - `Changements : … Garde pour l'instant : <ids>.` → `Changes: … Keeping for now: <ids>.`
   - `Rendu terminé:` / `Rendu échoué:` → `Render done:` / `Render failed:`
   - `Dossier de travail : <dir>` → `Work dir: <dir>`
   - `clip <id> : <file>` → `clip <id>: <file>`
   - any other machine-parsed line found while doing this (`RENDER:` already English).
   Exact English wording is the builder's call; every producer and every parser (skill, `pipeline.rs`, `commands.rs`, `claude.rs`, `validate.ts`, demo backend, `factory/cli.py`, test fixtures `fake_factory.*`, `stream_*.jsonl`) changes together.
3. **French text exists only as a translation of English**: the French side of `tr(fr, en)` / `tr_fmt!` / `tr_in` pairs, the `fr` table in `i18n.ts`, and French-specific rules in agent prompts (the subtitle checker's French rules, the French censor list). Any other French in tracked files — comments, identifiers, log/error strings not going through `tr`, example user messages in prompts and docs — becomes English.
4. **Tests follow:** tests asserting French output now assert English by default; tests covering French mode set the language explicitly and keep French expectations. Tests with real French content as data (French speech fixture, French subtitle text, the `été 2026` path with accents) keep it — that is data, not project language.
5. **Docs in English:** `CLAUDE.md`, `docs/*.md`, `docs/superpowers/**`, `app/README.md`, agent prompts, `SKILL.md`. Existing historical specs/plans are translated where they contain French prose; quoted French examples of the streamer's speech can stay when they illustrate French-mode behavior. `CLAUDE.md`'s constraint "user-facing text in French" becomes "user-facing text in English by default, French when the language setting is French".
6. **Skill wording:** `SKILL.md` says "talk to the user in English, or in French when `--lang fr` is given". Its example user requests ("garde 1, 3, 5 ; commence le 3…") become English examples, with a note that the user may write in either language.

## Non-goals

- Changing the clips' language. Hooks, titles, subtitles, Whisper's `language="fr"` stay as they are; making the language setting also mean the streaming language is the open-source spec's section 4, done later.
- Removing owner-specific content (channel name, fixtures, paths, email): open-source spec.
- Adding languages other than French and English.
- Renaming files: file and folder names are already English.

## Anti-goals

- The owner's French flow breaks or silently turns English after the change (CLI with `FACTORY_LANG=fr`, app with French chosen, `/clips … --lang fr`).
- A half-migrated protocol: one side sends `keep` while the other still parses `garde`.
- Existing per-VOD caches (`work/<vod-stem>/`) or a saved `lang.txt` stop working.

## Constraints

- Unchanged project constraints (no paid services, no Opus in the runtime flow, deps only in the uv venv, specs/prompts in English).
- The app keeps its saved language (`lang.txt` / localStorage `lang`): an owner who chose French keeps French.
- Full test suites green at the end: `uv run pytest -q -m "not realvod"`, `npm test` in `app/`, `cargo test` in `app/src-tauri/`.

## Designer's calls (check while reading)

- **First launch of the app still follows the OS language** (`detectLang(navigator.language)` in `main.ts`): a French Windows gets French on first launch, everything else English. The setting then sticks. Rationale: a French streamer installing the app should not have to hunt for the setting; "English by default" then means "when nothing says otherwise". The Python CLI and the skill have no OS detection and default to English.
- Protocol strings are switched outright, no backward compatibility with the old French ones: app, skill and Python ship together in one installer, and nothing outside the repo speaks this protocol.
- `pipeline.rs` always passes `--lang <code>` to the skill (both languages), so the skill never depends on its own default when run from the app.
- **French-only text the user sees becomes a `tr` pair, not plain English**, so French mode stays as French as today. Known cases: errors in `claude.rs` and `stream.rs`, the moment-type labels (`TYPE_FR`) and offset notice in `factory/page.py`, the `ValueError` in `factory/subtitles.py`. Writing the English side is part of this work.
- **Text only agents read is English only** (it is protocol, like goal 2). Example: `factory/checks.py` messages fed back to `clip-editor`/`layout-checker`. When the skill relays such a message to the user, it says it in the user's language, as it already does for agent reports.
- **The first-launch language reaches every side.** Today the front end detects the OS language but never tells Rust, which works only because both defaults are French. The detected language is sent to Rust (`api.setLang`) and saved like a user choice, so the skill and Python get the same language as the UI.
- **Terminal flow:** with `/clips … --lang fr`, the skill sets `FACTORY_LANG=fr` on every `factory` command, so Python output stays French.

## Left to the builder

- Exact English wording of protocol strings and messages.
- Order of work (suggested: protocol strings first across all sides with tests, then defaults, then stray French in code, then docs).

## When done

Update `2026-10-24-open-source-design.md`: note that English is now the default language (this spec), and adjust its section 5 line about `CLAUDE.md` to the wording chosen here.
