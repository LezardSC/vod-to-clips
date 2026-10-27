---
name: clips
description: Turn a Twitch VOD into vertical TikTok/Reels clips — prepares the VOD, proposes moments for validation, then edits the validated ones.
argument-hint: <VOD path> [Twitch link] [offset s] [--gui] [--lang en|fr]
model: sonnet
---

# /clips — VOD to Clips

Arguments: `$ARGUMENTS` = `<VOD path> [Twitch VOD link] [offset seconds] [--gui] [--lang en|fr]`. The path may be Windows-style (`d:/vods/...`). Talk to the user **in English**, or **in French when `--lang fr` is given** (the app's language setting; `en` is the default); below, "the user's language" means that one. The user may write in either language. In the terminal (not in `--gui` mode, where the app already sets it and only plain `uv run python -m factory ...` commands are allowed) with `--lang fr`, run every `factory` command with `FACTORY_LANG=fr` in its environment (`FACTORY_LANG=fr uv run python -m factory ...`) so its messages are French too. `--lang` is also the language the streamer streams in: a VOD prepared for the first time is transcribed in it. The clips themselves (hook, post title and description, summaries, subtitles) are written in the **clip language**, the language recorded when the VOD was first prepared, which can differ from the user's language: the agents write in it, so never translate them. In the terminal, a French streamer must give `--lang fr` for a new VOD, or it is transcribed in English. Machine-read lines (`Clip language:`, `Work dir:`, `clip <id>: <file>`, `Render done:` / `Render failed:`, `RENDER:`) are never translated. All commands run from the project root with `uv run python -m factory ...`. Spec: `docs/2026-10-21-clip-factory-design.md`.

The work directory is `work/<VOD file stem>/` (suffixed with a hash if another VOD already uses that name; the `prepare` output gives its path) (call it `<WD>`).

**GUI mode**: when `$ARGUMENTS` ends with `--gui`, you are driven by the desktop app, which runs the long mechanical steps itself and shows the moments on its own screen. The rules marked *GUI mode* below replace the normal ones; everything else is unchanged. Each user message arrives as a new turn of the same session. In GUI mode, write no text between tool calls: the app shows only your last message of each turn, so put everything the streamer needs in it, in plain words, with no command, file or agent names and no doubts about your own steps (a factory check that passes prints `OK`).

**Commands** (*GUI mode*, and always in the agents' prompts): run only the `uv run python -m factory ...` commands this skill gives, each on its own and as written, from the directory you start in: no `cd`, no `&&`, `;`, `|` or redirection, no other program (`jq`, `python -c`...). The app denies anything else, and a denied command stops the whole run. Read files with Read and Glob; read the transcript over a period with `uv run python -m factory words "<vod>" <start> <end>`.

## 1. Prepare

*GUI mode*: the app has already run `factory prepare`. Do not run it and do not relay its summary; go straight to step 2. Find `<WD>` with Glob `work/*`: it is `work/<VOD file stem>/` (characters Windows forbids become `_`, cut to 60 characters), or `work/<stem>-<size in hex>/` when two VODs share a name.

Run, in the background (it can take 10–30 min on a new VOD; cached steps are skipped on re-runs):

```bash
uv run python -m factory prepare "<vod>" [--twitch <link>] [--offset <s>]
```

Tell the user it started. When it finishes, relay its summary (duration, audio tracks, transcription device, chat status and offset). If it says the chat is disabled, mention why (e.g. VOD expired) — the factory still works without chat. Note the clip language from its `Clip language: <fr|en>` line (*GUI mode*: read it from `<WD>/state.json` → `transcribe.language`, `fr` when absent); every dispatch of `clip-selector`, `clip-editor` and `subtitle-checker` includes `clip language: <code>`.

## 2. Select moments

If `<WD>/moments.json` already exists (the VOD was processed before), do not redo the selection silently: ask the user once, in the user's language, whether to reuse the existing moments (give their count; they may include earlier time adjustments) or to redo the selection (this overwrites `moments.json`, as a new `clip-selector` pass). On reuse, skip the agent, run `check moments` and go to step 3; `layouts` keeps the layouts already computed for the same windows. On redo, or when there is no `moments.json`:

Dispatch the `clip-selector` agent with `<WD>`, the VOD path and the clip language, and nothing else. When it returns, run `uv run python -m factory check moments "<vod>"`. If there are **zero** moments, tell the user no moment cleared the quality bar and stop.

## 3. Layouts

```bash
uv run python -m factory layouts "<vod>"
```

Then dispatch the `layout-checker` agent with `<WD>`, the VOD path and all moment ids.

## 4. Validation page

```bash
uv run python -m factory page "<vod>"
```

It opens in the Windows browser. Tell the user (in the user's language): how many moments, one line each (number, time, type, hook; when the page shows both the file and live times, give both), and ask which to keep and any adjustments ("keep 1, 3, 5; start 3 ten seconds earlier; on 2 the camera is bottom left").

*GUI mode*: run `uv run python -m factory moments "<vod>"` instead of `page` (it prints the moments as JSON for the app; never open a browser). The app shows the moments itself, so keep the message short: the number of moments, then ask which to keep and any adjustments. No per-moment list. In step 5, re-run `factory moments` (not `page`) when the user wants to see the moments again.

## 5. Apply the answer

- Times in a request about one moment ("cut at 0:32", "the first 10 s") are clip times in the preview the streamer watched: 0:00 is the moment's `start` before this round, unless the time is clearly a VOD time (past the clip's length, or the streamer says so). Convert every time of the round to VOD seconds from that start before changing anything: moving a start first would shift the times that follow. Never shorten, lengthen or move a boundary the streamer did not ask about; if a request would take a moment past 180 s, say so and ask what to drop.
- Adding a passage that does not follow the moment ("add the scene at 50:42 before it"): leave the moment's window as it is and pass the request to `clip-editor` with the other adjustments: a recipe's spans may lie outside the moment's window, and the render extracts what they need. The framing stays the moment's layout, so tell the streamer when the added passage shows a different scene.
- Time adjustments: edit `start`/`end` in `<WD>/moments.json` and extend/trim `speakers` to match (seconds not covered by any label are subtitled as the streamer), re-run `check moments`. When the streamer widens a moment, the window may go up to 180 s; tell `clip-editor` it must cut it down to ≤ 90 s.
- New moment requested by the streamer ("there is a good moment around 2:28:20"): the local file may be trimmed, so a time can be in the file's reference or the Twitch live's. If the chat is enabled with a non-zero offset (`<WD>/offset.json`, offset = Twitch time − local time) and the streamer did not say which reference they used, ask once ("is that the file time or the Twitch live time?") — unless only one reading falls inside the file, then take it. For a live time, subtract the offset and say so. Without an offset, the time is a file time. Read the transcript around it, add the moment to `moments.json` with the next id (keep ids chronological only if no clip was rendered yet), then run `factory layouts` and `layout-checker` for that id.
- Layout corrections: edit `<WD>/layouts/<id>.json` (boxes in 1920×1080 source pixels; look at `<WD>/layouts/<id>_debug.png`), or re-dispatch `layout-checker` with the user's remark. Rebuild the page (`factory page`) only if the user wants to see it again.
- Unclear answer → ask once.

*GUI mode*: the app sends either `keep <ids>` (the final selection: go to step 6) or one message holding a whole round of changes: `Changes: [<id>] <request>; [<id>] <request>; [note] <note>. Keeping for now: <ids>.` Each `[<id>]` request is about that moment only; `[note]` is a free message (an answer to your question, a new moment…). Apply every request with the rules above (the moments not listed are kept as they are, never redone), re-run `factory moments`, reply in one or two short plain sentences saying what you changed (no table, no file, command or agent names: the app already shows the new moments, and folds this reply under its "new preview ready" notice; end with a question only when you need an answer before going on), and stop: do not start step 6. The app shows only the kept moments again (plus any you added) and the streamer either asks for another round or validates with `keep`.

## 6. Edit and render

```bash
uv run python -m factory extract "<vod>" --ids <ids>
```

Dispatch `clip-editor` with `<WD>`, the VOD path, the clip language, the validated ids and the user's adjustments verbatim. If its report ends with `FRAME REQUEST: <start>-<end> s — <question>` lines, dispatch `frame-scout` with `<WD>`, the VOD path, the period and the question (one dispatch per request; run them in parallel when independent), then re-dispatch `clip-editor` for the affected ids, with the clip language and the scout's time codes verbatim. `frame-scout` can also be dispatched at any time when the streamer says a clip does not show something ("you can't see the cube"). Then dispatch `subtitle-checker` with `<WD>`, the VOD path, the clip language and the ids: it proofreads the subtitles (Whisper mistakes) and censors words TikTok penalises, writing `<WD>/subs/<id>.json`. Then:

```bash
uv run python -m factory render "<vod>" --ids <ids>
```

If a render fails, route the error (once per id) and render again: a recipe error (spans, zooms, popups) goes back to `clip-editor`; a subtitles error (`subtitles …`, or `sous-titres …` when the factory runs in French) goes back to `subtitle-checker`. Whenever `clip-editor` changes a recipe's spans, re-run `subtitle-checker` for that id before rendering.

*GUI mode*: never run `factory render`; the app renders. After `subtitle-checker`, end your reply with a last line that is exactly `RENDER: <comma-separated ids>` (e.g. `RENDER: 1,3,5`), with nothing after it, and stop. The app then sends a message:
- `Render failed:` followed by the error: route it exactly as the render-failure rules above say (recipe error → `clip-editor`, subtitles error → `subtitle-checker`, re-running `subtitle-checker` after span changes), then end again with a `RENDER:` line listing only the ids to render again.
- `Render done:` followed by the rendered files: go to step 7.

## 7. Report

Give the output folder (the folder of the rendered files), one line per clip (file name, duration, title), the subtitle fixes and censored words reported by `subtitle-checker`, and mention that each clip has a `.txt` with the title and description to post, and a `_safezone.png` showing that nothing important sits under TikTok's buttons. Ask the user for feedback on the clips.
