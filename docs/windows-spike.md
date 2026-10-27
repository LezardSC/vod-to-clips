# Native Windows spike (GUI plan, Phase 1 Task 4)

> **Historical record.** Since 2026-10-25 the project is English-first: English is the default language, French is a setting, and the internal protocol strings quoted here changed (`garde` → `keep`, `Changements :` → `Changes:`, `Rendu terminé:` / `Rendu échoué:` → `Render done:` / `Render failed:`, `Dossier de travail :` → `Work dir:`). French strings below are the values at the time. See `docs/superpowers/specs/2026-10-25-english-first-design.md`.

Run on 2026-10-23, Windows 11 Home, PowerShell + Git Bash, NVIDIA GPU with `--extra cuda`, Claude Code 2.1.309 (Pro plan).
Test VOD: `2026-10-22_21-01-35.mp4` (122 min), plus a 20 min cut of it (`-ss 1800 -t 1200 -c copy`) for the full `/clips` run.

Status: **gate passed** for `prepare`, `layouts`, `page`, `moments`, `extract`, `render` and headless `claude`. Items marked **TODO (author)** need a human.

## Results

| Step | Result |
|---|---|
| 2. `prepare` on the full VOD, `--extra cuda` | Completes. French summary printed. Chat disabled until `TWITCH_DOWNLOADER` is set, then `--force chat` gave 550 messages, offset -6.0 s. |
| 2. `prepare` on the 20 min cut | Chat 44 messages, offset **1793.6 s** (expected 1800 - 6.0 = 1794: the offset detection also works on a trimmed file). |
| 2. `layouts` / `page` / `moments` / `extract` / `render` | All exit 0. Render of a 30.2 s clip took ~5 s. Output is 1080x1920 h264 + aac, `.txt` and `_safezone.png` written. |
| 4b(a) Impact subtitles | Frames extracted from the rendered clip show Impact with accents ("Après"), yellow current word. The `fontsdir` escape survives the subprocess list. |
| 3. `claude auth status` | JSON with `"loggedIn": true`, `authMethod`, `subscriptionType`. |
| 3. `claude -p ... --output-format stream-json --verbose` | Works (exit 0, ~6 s, 6 lines: `system` hook_started / hook_response / init, `assistant`, `rate_limit_event`, `result`). Accents and `✓` round-trip as UTF-8. |
| 4b(b) `factory moments` through a pipe | Exit 0, stdout is valid UTF-8 JSON (non-ASCII kept), French progress on stderr ("Aperçu du moment 1/4…"). |
| 4b(c) CPU fallback | `transcribe` on 120 s of speech: **8.2 s on cuda, 85.1 s on cpu** (large-v3, model load included). |
| 4b(d) `FACTORY_HOME` / `FACTORY_CLIPS` / `FACTORY_FONTS` | Read from the environment in a fresh process (`factory.config`). |
| 4b(e) Work-dir names | Fixed, see below. |

## Claude Code on Windows

- Requirements (code.claude.com/docs/en/setup): Git for Windows is **optional**. Without it Claude Code uses the PowerShell tool instead of Bash. If Git Bash exists but is not detected, set `CLAUDE_CODE_GIT_BASH_PATH` (a file named `bash.exe`/`sh.exe`) in `settings.json`. Error when neither shell is found: "Claude Code on Windows requires either Git for Windows (for bash) or PowerShell".
- Git for Windows is installed on the test machine, so "works without Git" was **not** verified here.
- Headless runs print `Warning: no stdin data received in 3s, proceeding without it` when stdin is an open, empty pipe. The runner must spawn `claude` with stdin closed / null.
- A `rate_limit_event` is emitted per run: `rate_limit_info.unifiedWindows.five_hour.utilization` and `seven_day.utilization` (0..1), plus `resetsAt` (epoch s). After the whole spike session: five_hour 0.11, seven_day 0.36. Cost of a `/clips` run: see "Quota cost of a `/clips` run".
- A user-level SessionStart hook ran in the headless call (`hook_started`/`hook_response`). Expect user hooks to run in the app's Claude sessions.
- Any Python child that prints to a pipe uses cp1252 unless told otherwise (a plain `print` of `✓` crashed during the spike). The app must start Python children with `PYTHONUTF8=1`; `factory` itself already reconfigures stdout/stderr.

## Quota cost of a `/clips` run

Measured with the `rate_limit_event` of a headless haiku call before and after one `/clips` run on the 20 min cut, with a single clip taken through to the end (Pro plan):

| Window | Before | After | `resetsAt` |
|---|---|---|---|
| `five_hour` | 0.14 | 0 | 1792793400 -> 1792811400 (+18000 s) |
| `seven_day` | 0.36 | 0.37 | 1792832400 (unchanged) |

- **`five_hour` is not usable**: the window rolled over during the run, so the "after" 0 belongs to the new window. The run consumed some of the 14 % that were already used, and almost nothing afterwards; the real delta is unknown.
- **`seven_day` gives about +1 point** (0.36 -> 0.37, same window). Utilization is rounded to 0.01, so the real cost is 0.5 to 1.5 points. It also counts anything else the account did between the two calls (the two measurements come from different sessions).
- **Order of magnitude only**: ~1 % of the weekly quota for a 20 min extract and one finalized clip. Real VODs last 2 h or more, so `clip-selector` should cost up to ~6x more (roughly linear in transcript length), and `clip-editor` / `layout-checker` / `subtitle-checker` scale with the number of validated clips. A guess of 3 to 10 % per full run is plausible but extrapolated, not measured.

## `/clips --gui` headless (Task 5 step 2)

Run on 2026-10-24 on the 20 min cut (which already had a `moments.json`), three turns of one session, each `claude -p ... [-r <id>] --output-format stream-json --verbose --permission-mode acceptEdits --allowedTools "Bash(uv run python -m factory:*)" Read Write Edit Glob Agent Skill` with stdin closed. Raw streams kept (gitignored) in `.superpowers/gui_streams/gui_turn{1,2,3}.jsonl` for the Task 7 fixtures.

| Turn | Prompt | Time | Outcome |
|---|---|---|---|
| 1 | `/clips "C:\vods\…_extrait20.mp4" <link> --gui` | 17 s | `prepare` skipped, `<WD>` found with Glob, asks reuse or redo of the 4 existing moments. |
| 2 | `réutilise les moments existants` | 21 s | `check moments` + `layouts`, `layout-checker`, `factory moments`; short French message (count + "lesquels garder ?"). |
| 3 | `garde 1` | 48 s | `extract`, `clip-editor`, `subtitle-checker`, no render; the reply ends with `RENDER: 1`. |

Findings for the app:
- **Several `result` lines per process.** In turn 2, `layout-checker` ran as a background task: the stream emitted a first `result` ("le layout-checker est en cours…"), then a second `system`/`init`, the rest of the turn and a second `result`. Turn 3's `extract` also ran as a background task. The runner must treat the process exit as the end of the turn (the last `result` decides `Finished`), and a `RENDER:` line can only be trusted in the last `result`. Background tasks show up as `system` `task_started` / `task_progress` / `task_notification`, useful for progress.
- **No tool missing from the allowlist.** Denied calls (`permission_denials` in `result`) were all ad-hoc shell: the main agent's `ls`/`Get-ChildItem` (turn 1) and `clip-editor`'s `cd … && python -c` / `grep` / heredoc writes (turn 3). Each time the agent fell back to Glob/Read/Write and finished. Read-only commands (`head`, `jq`) and `mkdir`/`echo >` inside the project were allowed by `acceptEdits`. Allowlist kept as is; the wasted turns are a cost, not a failure.
- The first turn can be a question (reuse or redo the moments), not the validation question: the app must show any reply in the chat, not only after `factory moments`.
- The reply before `RENDER:` may say "Je lance le rendu": acceptable, the app starts the render right after.

## Windows failures found and fixed in `factory`

1. `UnicodeEncodeError` writing the transcript: text files were opened with the locale encoding (cp1252). Every text read/write that can hold non-ASCII now passes `encoding="utf-8"` (commit db953cb).
2. `PermissionError WinError 32` in `frame_sheets`: images were not closed before the frames were deleted (ec37283).
3. PATH de-duplication for the CUDA DLL directories did not treat `/` and `\` as equal (ec37283).
4. Agents wrote `moments.json` in cp1252; `load_json` now tries UTF-8 then cp1252 (b672dcd).
5. Work-dir names: a stem with `<>:"/\|?*`, a trailing dot, or more than ~60 characters broke directory creation (260 character path limit). Names are sanitised and cut to 60 characters; shorter plain names are unchanged, so existing caches stay valid.
6. Tests assumed Linux paths (`/mnt/d/clips`); they use `config.CLIPS_ROOT` now.

Unit tests: 209 passed (`-m "not realvod and not slow"`).

## TODO (author)

- Step 4: redo the usage measurement on a full-length VOD with a realistic batch of validated clips, ideally right after a five-hour window reset (see "Quota cost of a `/clips` run"). Command: `$null | claude -p "ok" --model haiku --output-format stream-json --verbose | Select-String rate_limit_event` (PowerShell), before and after.
- Step 4: wall time of `prepare` on the full 122 min VOD (GPU) and, if wanted, CPU.
- 4b(b): whether a console window flashes when `factory` / `claude` are spawned from a GUI process (needs `CREATE_NO_WINDOW`); only observable from the Tauri app.
- 4b(c): the real "extra off" path (venv without the `cuda` extra). The CPU path itself was exercised by forcing the device.
- Confirm Claude Code works on a machine without Git for Windows.
