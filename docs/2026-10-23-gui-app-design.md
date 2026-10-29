# VOD to Clips GUI — design

Status: draft for approval (2026-10-23). Companion to `2026-10-21-clip-factory-design.md`, which stays the source of truth for clip behavior.

## Intent

VOD to Clips works well for its author inside Claude Code. The author wants friends (French Twitch streamers, **no technical knowledge, Windows**) to use it too. They cannot be expected to use a terminal or Claude Code directly, and the author will not pay tokens for them.

Deliverable: a **Windows desktop app** a friend installs and double-clicks. It drives the friend's own Claude Code (their own subscription) and the existing `factory` package, so nothing about clip quality or editing logic is rewritten.

## Goals

- One app, one `.exe` to launch. No terminal, ever visible.
- Same flow as today: pick a VOD (+ optional Twitch link for chat) → agents work with live progress → moments are validated → clips are edited and rendered → output folder is shown.
- Validation happens **inside the app**: moment list with checkboxes, vertical video preview of each proposed clip, and a free-text chat with the agent until the user validates.
- Guided first run: the app installs what it can and walks the user through the rest (Claude Code install and login).
- The streamer's skill, agents and `factory` stay the single source of truth; improvements to them reach the app without app changes where possible.
- Leave room for later personalization (chat font/colors, etc.) without redesign.

## Non-goals (v1)

- Real visual design: v1 is minimal and functional (decided by the author).
- Personalization settings (font, colors): later.
- Hosting anything: no server, no accounts, no shared API. Every user runs everything on their own machine with their own Claude subscription.
- macOS builds. (Linux was added in 0.3.0, see *Linux* below.)
- Optimizing for machines without an NVIDIA GPU: Whisper falls back to CPU and may be slow; accepted for now, revisited later.

## Anti-goals

- Anything that makes the author pay for a friend's usage (paid services, shared API key).
- Depending on the author being available for routine use (the author will help with first installs, but the app must be self-explanatory).
- Using Opus in the runtime flow (project constraint); no paid services (project constraint).

## Constraints

- User-facing text in English by default, French when the language setting is French (first launch follows the Windows language); specs, agent prompts, code comments, commits in English.
- Python dependencies only in the uv venv (project constraint).
- Users need at least the 20 €/month Claude plan; the app shows a note saying so and that a long VOD uses a lot of quota, so usage should be reasonable. Real quota consumption of one long VOD on that plan is **unmeasured** and must be tested before telling friends it works.

## Decisions (made with the author)

- **Shell: Tauri** (Rust backend + web frontend in the system WebView2). Chosen over egui because the clip preview needs real video with sound, which a `<video>` element gives for free. The frontend is kept minimal: plain HTML/CSS/TypeScript or one very light framework, no heavy stack.
- **Rust does the orchestration of processes**; no Python server. The existing CLI (`python -m factory ...`) is the interface to mechanical work.
- **Python is installed at first launch**: the app ships `uv.exe`; on first run it fetches Python 3.12 and syncs the project's `uv.lock`. CUDA packages are only fetched if an NVIDIA GPU is detected, otherwise CPU.
- **ffmpeg and TwitchDownloaderCLI are downloaded at first launch** (both open source, distributed as Windows executables on GitHub), with a progress bar. No manual step for the user; `factory/chat.py` currently reads the path from `TWITCH_DOWNLOADER`, the app sets it.
- **Claude Code is the user's own install.** The app detects it and guides the install and login step by step.
- **Agents are driven by running the user's `claude` non-interactively** (streamed JSON output, session resume for the conversation), not by the Agent SDK with subscription login (terms of use unclear for third-party apps).
- **Linux (0.3.0): Ubuntu 24.04+ / Debian 13+ only**, as a `.deb` built on `ubuntu-24.04`; other distributions wait for issues. ffmpeg and the GStreamer H.264 plugins (clip playback in WebKitGTK) are `.deb` dependencies from apt, not downloads; TwitchDownloaderCLI's Linux build is downloaded like on Windows. `claude auth login` opens through `x-terminal-emulator`. The app sets `FACTORY_WSL=0`, so the factory keeps Linux paths even when the app runs inside WSL. Subtitle and bubble fonts are bundled (Anton, Liberation Sans) on both OSes.

## Architecture

```
Tauri app (single .exe)
├─ Frontend (WebView2): screens, <video> preview, chat box
└─ Rust backend
   ├─ setup: detect/install uv, Python env, ffmpeg, TwitchDownloaderCLI, check `claude`
   ├─ claude runner: spawns `claude -p` with the /clips skill, streams events to the UI,
   │                 resumes the session for each user message
   ├─ factory runner: spawns `uv run python -m factory ...` where the UI needs it directly
   └─ file reader: reads work/<vod>/ (moments.json, layouts, clip previews) for the UI
```

Bundled with the app: `factory/`, `models/`, `.claude/` (skill + agents), `pyproject.toml`, `uv.lock`, `uv.exe`.

### Screens (see the mockup agreed in conversation)

1. **VOD choice**: file picker / drag-drop; optional Twitch link; start button. First launch shows tool installation progress here.
2. **Progress**: step list with short status messages, progress indicator, cancel.
3. **Validation**: three columns — moment list with checkboxes; vertical video preview with title/description; chat with the agent. Checkboxes feed the agent as a message ("keep 1, 3, 5") — the skill's step 5 handles it. Each moment has its own change box beside it (horizontal extract, vertical still, change box side by side), plus one general note; when any is filled, the Validate button sends every request of the round as one `Changes: …` message instead, the agent applies them and shows the moments again (previews of unchanged moments are cached, so not remade), and the next round shows only the kept moments (checked or asked about, all pre-checked) plus any added one. Rounds repeat until a round has no change, which sends "keep …".
4. **Rendering progress**, then **Clip review** *(2026-10-27)*: one card per rendered clip (playable video, post title and description, request box); "Send changes" sends one `Clip changes: …` round, Claude re-edits and the app re-renders only the clips concerned, then shows the screen again; "Finished" shows the output folder with the open-folder button.
5. **Resume choice** *(2026-10-27)*: opening a VOD that already has moments asks before Claude starts: Review the finished clips (only when rendered clips still exist), Back to the moment preview, or Start over. The choice is passed to the skill as `--start clips|moments|new`.

### Skill integration (author's call, to be confirmed by the plan)

The `/clips` skill keeps orchestrating (prepare → select → layouts → validation → edit → render). Needed changes to it: a mode that **does not open the HTML validation page** and instead leaves the data in `work/<vod>/` for the app to display, and messages that are clean enough to show to the user. The app builds the moment list from `moments.json` and the layout/preview files rather than from the old page.

## Left to the builder

- How the app learns progress from a headless Claude run (parsing the event stream vs. explicit status files written by the skill).
- Exact clip preview source for the validation screen (reuse of the `page` command's preview clips vs. new ones).
- Frontend tooling, installer packaging (Tauri bundler / NSIS), GPU detection method, update mechanism.
- Where the app stores its work cache and where clips go (today `work/` and `/mnt/d/clips/<date>/`; on friends' machines this needs a user-chosen, Windows-native location).

## Risks and open points

- **Factory on native Windows is unproven.** Today it runs from WSL (`/mnt/d/...` outputs). Friends are on native Windows: paths, `uv` invocation, ffmpeg in PATH and the downloader `.exe` handling must be verified. First plan task should be a spike running `prepare` on a short VOD on native Windows.
- **Claude Code on native Windows**: confirm current install requirements and non-interactive flags before building the guided install.
- **Quota**: unmeasured, see Constraints.
- **Terms of use** for driving a user's own `claude` from an app: running their locally installed CLI is the intended path, but should be double-checked before distributing widely.
- **Whisper speed on CPU** for multi-hour VODs.
