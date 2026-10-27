# Test environment (demo mode + cache re-render) — design

> **Historical record.** Since 2026-10-25 the project is English-first: English is the default language, French is a setting, and the internal protocol strings quoted here changed (`garde` → `keep`, `Changements :` → `Changes:`, `Rendu terminé:` / `Rendu échoué:` → `Render done:` / `Render failed:`, `Dossier de travail :` → `Work dir:`). French strings below are the values at the time. See `docs/superpowers/specs/2026-10-25-english-first-design.md`.

Target release: 0.1.3. Branch: `feat/test-environment`, PR into `0.1.3`.

## Intent

Testing a design or behavior change today means a real run: a real VOD, a real Twitch link and real Claude Code tokens, plus the waiting time for prepare, selection and editing. That's too expensive and too slow for things that don't need fresh Claude judgment, like the look of the validation screen or the color of the subtitles.

The goal is a test environment where those changes can be checked at **zero tokens**, with **as little compute and waiting as possible**.

## Goals

1. **App demo mode.** Launch the desktop app so that it plays back a saved run instead of calling Claude or the factory. Every screen (VOD picker, progress, validation, done) can be reached in seconds with realistic content: real preview videos and stills, hooks, Claude's messages. The buttons (validate, chat message, change request, cancel) get scripted answers, so the flow can be clicked through.
2. **Re-render from cache.** One command re-renders an already edited clip from its saved recipe, with no Claude, so changes to subtitles, hook, chat pop-ups, zooms… can be checked on a real MP4 in seconds. The user said an already edited clip is good enough. Fresh Claude choices aren't needed for this.
3. **Frozen test material**, kept apart from `work/`, so a real run never overwrites or changes it.

## Non-goals

- Cheap real runs with Haiku, and testing changes to the agents' prompts or the `/clips` skill. The user put these off until later.
- Automated tests of the visual result (screenshots, pixel diffs).
- Shipping the demo mode to users: it's for development only.

## Anti-goals

- The demo mode leaks into the installed app, or a real run behaves differently because of it.
- The demo or the re-render writes into a real `work/<vod>/` cache, or into the real clips folder (`/mnt/d/clips/…` / `Vidéos\clips`).
- Anything in it spends Claude tokens or needs network access.
- Keeping it up to date gets heavy. A change to the screens shouldn't need hand-editing a long event script.

## Current state (what it builds on)

- The frontend only knows the run through Tauri events (`phase`, `step`, `say`, `progress`, `quota`, `moments`, `done`) and commands in `app/src/api.ts` (`startJob`, `sendMessage`, `confirmSelection`, `cancelJob`, `claudeStatus`, `runSetup`…). The validation screen only needs the `moments` payload: one entry per moment with `preview` (MP4), `still` and `debug` (PNG) as absolute paths, shown through `convertFileSrc`.
- `factory moments <vod>` builds that payload. `factory render <vod> --ids …` renders from `recipes/`, `layouts/`, `subs/`, `chat.json` and `extracts/<id>.mp4`. It only re-extracts from the VOD when the recipe's spans fall outside the extract.
- `work/2026-10-22_21-01-35_extrait20/` is a real cache of a 20-minute extract: 4 moments, 4 layouts with debug stills, recipe and subtitles for moment 1, an 11 MB extract. Good source material. The full VOD (`C:/vods/…_extrait20.mp4`, 720 MB) shouldn't be needed.
- The Rust tests already use a fake `claude` and a fake `factory` (`app/src-tauri/tests/fixtures/`). They show the replay idea, but they're test-only.

## Design

### Test material: a demo snapshot

- A new factory command (my call: `uv run python -m factory demo-snapshot <work-dir>`) copies what the demo and the re-render need from a real work cache into a fixed folder, `dev/demo/` at the repo root (gitignored):
  - everything `render_clip` reads: `moments.json`, `layouts/`, `recipes/`, `subs/`, `extracts/`, `chat.json`, `chat_raw.json` (badges, emotes and names for the chat pop-ups), `transcript.json` (`clip_words`), `state.json` (`speakers_for`), and `info.json`/`source.json`;
  - the validation assets (previews, stills, debug PNGs), produced once by the same code as `factory moments` while the source VOD is still around. `build_assets` normally writes under the real clips folder (`output_dir/_validation`), so the snapshot points its output at `dev/demo/` instead;
  - a `demo.json` holding the `moments` payload with paths **relative** to `dev/demo/`, plus a short sample of Claude's messages (the `say` lines). The cache doesn't store them, so they're written by hand once.
- My call: the snapshot also ships a second, hand-written **showcase recipe** that uses the features moment 1's recipe doesn't (chat pop-ups on real `chat.json` ids, a content zoom), inside its extract's window. Every render feature can then be checked from day one. The current `extrait20` cache has only one edited clip (`recipes/1.json`: no pop-ups, face zooms only).
- My call: the snapshot stays out of git (previews and extracts are tens of MB). It's rebuilt from any cache with one command, so a fresh clone needs one real run, or a copy of the folder, before the demo works. The demo says so clearly when `dev/demo/` is missing.
- Large audio files (`audio_*.wav`, `twitch_audio.m4a`) and the timeline aren't copied. Neither the demo nor the re-render uses them.

### App demo mode

- Started with `npm run demo` in `app/` (my call): `tauri dev` with a Vite env variable (`VITE_DEMO=1`) set. `npm run dev`, `tauri dev` and `npm run bundle` are unchanged, and a release build never contains the demo code path (dead-code-eliminated behind `import.meta.env.VITE_DEMO`).
- My call: the fake sits at the **frontend `api` layer**. In demo mode, `api.ts` exports a scripted implementation with the same signatures instead of the `invoke`/`listen` one. The Rust side and Claude are never touched. This keeps the real WebView (same rendering, `convertFileSrc` works) and Vite hot reload for TS/CSS edits, and it's as cheap to keep up as `api.ts` itself.
- The scripted implementation:
  - **First-launch screens are covered too** (the user wants them for testing other things). The scenario picked on the dev bar sets how they behave:
    - `runSetup` → by default emits a quick scripted `setup_progress` sequence (a few steps, fraction 0 → 1) then resolves. A "setup error" scenario rejects with a French first line plus a raw detail block (the shape `setup.ts` splits on `\n`), then succeeds on "Réessayer";
    - `claudeStatus` → Ready (fake subscription) by default, Missing or NotLoggedIn in those scenarios. In NotLoggedIn, `openClaudeLogin` is a no-op and the next status check returns Ready, so the login flow can be clicked through;
    - a `Failed` with reason Login re-runs `claudeReady()` like the real app, and so goes through the NotLoggedIn screen.
  - A fixed `quota`.
  - `startJob` → emits a short progress sequence (Preparing → Selecting with a few `step`/`progress`/`say` lines, a fraction of a second apart), then `moments` from `demo.json` and `Validating`.
  - `sendMessage` during validation → busy, one canned `say` answer, then the same moments again (Validating).
  - `confirmSelection` → Editing → Rendering → `done` listing the demo's rendered clips (or the extract if there's no render), ok = true.
  - `cancelJob` → Idle; a sequence still playing stops emitting.
  - `openOutput` → opens `dev/demo/` (or does nothing).
  - `getLang`/`setLang` → kept in memory.
- The absolute path of `dev/demo/` gets to the frontend through Vite (`define`, computed in `vite.config.ts`), so the relative paths in `demo.json` can be resolved for `convertFileSrc`. The Tauri asset scope must allow that folder in dev.
- **Jumping straight to a screen:** a small dev-only bar (my call), shown only in demo mode, with buttons such as "Installation", "Erreur d'installation", "Claude absent", "Connexion", "VOD", "Progression", "Validation", "Fini", "Échec". The first-launch ones restart the app's startup sequence (setup, then the Claude check) under that scenario. Each one drives the scripted events to put the app in that state, so tweaking the validation screen doesn't mean clicking through the start every time. It's also reachable through a URL parameter or env variable (for example `VITE_DEMO_SCREEN=validate`) to open there directly.
- Failure states worth reaching from the bar: a `Failed` phase with each reason (Login, Quota, Claude, Factory) and a detail, and a `done` with ok = false, so error banners can be designed too.

### Re-render from cache

- One command (my call: `uv run python -m factory demo-render [--ids 1] [--open]`) renders from `dev/demo/`. It uses the real `render_clip` on the snapshot as its work dir (a `WorkDir` rooted at `dev/demo/`, with no real VOD), and writes the MP4 to `dev/demo/out/`, never to the real clips folder. `--open` opens the result in the default player.
- It must work with no source VOD. If a recipe needs footage outside the extract, it fails with a clear French message instead of looking for the VOD.
- Typical loop: change the subtitle style in `factory/subtitles.py` (or wherever the style lives), run `demo-render --open`, look, repeat. No tokens, a few seconds per clip.
- To test a different recipe choice (a zoom, another hook) without Claude, hand-edit `dev/demo/recipes/<id>.json`. `factory check` still validates it.

## Constraints

- No paid services, no Claude calls, no network in either mode.
- Python deps only in the uv venv; no new npm runtime dependency.
- User-facing text in French (the dev bar labels and error messages included); spec/code comments in English.
- `dev/` is gitignored. Real `work/` and clips folders are never written.
- Existing tests keep passing (`uv run pytest -q`, `npm test`, `cargo test`).

## Left to the builder

- Exact file and function layout (e.g. `app/src/demo/*.ts`), the timing of the scripted events, the dev bar's look.
- Whether `demo-snapshot` and `demo-render` are factory subcommands or a small script, as long as they run through `uv run`.
- How the asset scope is widened for `dev/demo/` in dev only.
- Tests: unit tests for the snapshot (right files copied, relative paths) and for the scripted API (event order for each command), in the existing test style.
