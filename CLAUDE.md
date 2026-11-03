# vod-to-clips

VOD to Clips, for French- or English-speaking Twitch streamers: `/clips <VOD> [Twitch link]` turns a VOD into vertical TikTok/Reels clips after the streamer validates a list of moments.

- Spec: `docs/2026-10-21-clip-factory-design.md` — read it before changing behavior.
- Orchestration: `.claude/skills/clips/SKILL.md`; judgment agents (Sonnet): `.claude/agents/clip-selector.md`, `layout-checker.md`, `clip-editor.md`.
- Mechanical work: Python package `factory/` (`uv run python -m factory <prepare|layouts|page|extract|render|check|prefs|clips|retire|retitle|cliptime|diff|prune-subs|edit|history|subs> ...`). Agents write JSON validated by `factory/schemas.py`; scripts apply it.
- Per-VOD cache: `work/<vod-stem>/`. Output: `~/Videos/clips/<date>/` on Windows, `~/clips/<date>/` on Linux and WSL (`FACTORY_CLIPS` overrides).
- Platforms: the app ships for Windows (NSIS) and Ubuntu 24.04+/Debian 13+ (`.deb`, ffmpeg from apt). `config.IS_WSL` (`FACTORY_WSL` overrides; the Linux app sets 0) decides whether tools are Windows programs. Fonts are bundled in `factory/fonts/` (OFL/Apache: Anton, Liberation Sans and the subtitle fonts of `config.SUB_FONTS`), the same on every OS.
- Preferences (0.4.0, spec `docs/2026-11-02-preferences-design.md`): the app saves them and passes `FACTORY_PREFS`; `factory extract` snapshots them to `<WD>/preferences.json` (`WorkDir.prefs()`, defaults when absent); `factory prefs <vod>` prints them for the agents.
- Manual edits (0.5.0, spec `docs/2026-11-02-manual-edits-design.md`): the review screen's clip card (tabs Trim / Subtitles / Text / Ask the agent, Undo) edits without Claude via `factory edit <vod> <id> '<json>'` (re-renders right away), `factory subs --json` (words) and `factory history snapshot|prune|undo|finish <vod> [id]`; Undo covers manual and agent changes; during a review replaced clips wait in the work dir and "Finished" keeps only the pre-review version in `previous/`.
- Language: `FACTORY_LANG` / `--lang en|fr` (default en) is the user's language and the stream's; `prepare` records it per VOD (`WorkDir.language()`, French for older work dirs) and later steps use the recorded one.
- Test environment (no Claude, no VOD): `uv run python -m factory demo-snapshot <vod>` once, then `npm run demo` in `app/` (screens, dev bar) and `uv run python -m factory demo-render [--ids N] [--open] [--prefs FILE]` (re-render clips into `dev/demo/out/`, optionally with a preferences JSON).
- Tests: `uv run pytest -q` (`-m "not realvod"` offline; `slow` loads Whisper / renders video). Layout tests need the private `vod-to-clips-fixtures` repo (real stream captures) cloned next to the project or at `VOD_TO_CLIPS_FIXTURES`; they skip without it. Never commit real viewer names, chat messages or stream captures.
- Constraints: no paid services, no Opus in the runtime flow, deps only in the uv venv, specs/agent prompts in English, user-facing text in English by default, French when the language setting is French.
