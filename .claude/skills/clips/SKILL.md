---
name: clips
description: Turn a Twitch VOD into vertical TikTok/Reels clips — prepares the VOD, proposes moments for validation, then edits the validated ones.
argument-hint: <VOD path> [Twitch link] [offset s] [--gui] [--lang en|fr] [--start new|moments|clips]
model: sonnet
---

# /clips — VOD to Clips

Arguments: `$ARGUMENTS` = `<VOD path> [Twitch VOD link] [offset seconds] [--gui] [--lang en|fr] [--start new|moments|clips]`. The path may be Windows-style (`d:/vods/...`). Talk to the user **in English**, or **in French when `--lang fr` is given** (the app's language setting; `en` is the default); below, "the user's language" means that one. The user may write in either language. In the terminal (not in `--gui` mode, where the app already sets it and only plain `uv run python -m factory ...` commands are allowed) with `--lang fr`, run every `factory` command with `FACTORY_LANG=fr` in its environment (`FACTORY_LANG=fr uv run python -m factory ...`) so its messages are French too. `--lang` is also the language the streamer streams in: a VOD prepared for the first time is transcribed in it. The clips themselves (hook, post title and description, summaries, subtitles) are written in the **clip language**, the language recorded when the VOD was first prepared, which can differ from the user's language: the agents write in it, so never translate them. In the terminal, a French streamer must give `--lang fr` for a new VOD, or it is transcribed in English. Machine-read lines (`Clip language:`, `Work dir:`, `clip <id>: <file>`, `Render done:` / `Render failed:`, `RENDER:`) are never translated. All commands run from the project root with `uv run python -m factory ...`. Spec: `docs/2026-10-21-clip-factory-design.md`.

The work directory is `work/<VOD file stem>/` (suffixed with a hash if another VOD already uses that name; the `prepare` output gives its path) (call it `<WD>`).

**GUI mode**: when `$ARGUMENTS` contains `--gui`, you are driven by the desktop app, which runs the long mechanical steps itself and shows the moments on its own screen. The rules marked *GUI mode* below replace the normal ones; everything else is unchanged. Each user message arrives as a new turn of the same session. In GUI mode, write no text between tool calls: the app shows only your last message of each turn, so put everything the streamer needs in it, in plain words, with no command, file or agent names and no doubts about your own steps (a factory check that passes prints `OK`).

**Commands** (*GUI mode*, and always in the agents' prompts): run only the `uv run python -m factory ...` commands this skill gives, each on its own and as written, from the directory you start in: no `cd`, no `&&`, `;`, `|` or redirection, no other program (`jq`, `python -c`...). The app denies anything else, and a denied command stops the whole run. Read files with Read and Glob; read the transcript over a period with `uv run python -m factory words "<vod>" <start> <end>`.

## 1. Prepare

*GUI mode*: the app has already run `factory prepare`. Do not run it and do not relay its summary; go straight to step 2. Find `<WD>` with Glob `work/*`: it is `work/<VOD file stem>/` (characters Windows forbids become `_`, cut to 60 characters), or `work/<stem>-<size in hex>/` when two VODs share a name.

Run, in the background (it can take 10–30 min on a new VOD; cached steps are skipped on re-runs):

```bash
uv run python -m factory prepare "<vod>" [--twitch <link>] [--offset <s>]
```

Tell the user it started. When it finishes, relay its summary (duration, audio tracks, transcription device, chat status and offset). If it says the chat is disabled, mention why (e.g. VOD expired) — the factory still works without chat. Note the clip language from its `Clip language: <fr|en>` line (*GUI mode*: read it from `<WD>/state.json` → `transcribe.language`, `fr` when absent); every dispatch of `clip-selector`, `clip-editor` and `subtitle-checker` includes `clip language: <code>`.

## 2. Select moments

**Streamer's instructions.** When `<WD>/instructions.txt` exists, read it: the instructions the streamer gave for this VOD on the app's start screen (what kind of moments to favour, what to focus on, which part of the stream…). On a new selection, the selector gets its path (below). With `--start moments` or `--start clips`, keep it in mind for the rounds that follow and pass its path to `clip-editor`; never redo anything because of it. The streamer may also have processed only part of the VOD (the `prepare` summary says `Processed part:`, and the timeline only covers it): moments are only proposed there.

*GUI mode* with `--start` (the app asked the streamer before starting you, so never ask again):
- `--start new`: redo the selection below without asking (the app already moved the old clips aside).
- `--start moments`: reuse `moments.json` without asking: run `check moments`, reply in one short sentence that the moments are ready for changes, and stop (the app already shows them). The next message is a round of step 5.
- `--start clips`: find `<WD>`, reply in one short sentence that the finished clips are ready for changes, and stop. The next message is a `Clip changes:` round of step 8.

Otherwise, if `<WD>/moments.json` already exists (the VOD was processed before), do not redo the selection silently: ask the user once, in the user's language. In the terminal, first run:

```bash
uv run python -m factory clips "<vod>"
```

When its `clips` list is empty (and always in *GUI mode* without `--start`), ask whether to reuse the existing moments (give their count; they may include earlier time adjustments) or to redo the selection (this overwrites `moments.json`, as a new `clip-selector` pass). When it lists clips, ask a three-way question instead:
- **Review the finished clips** (give their count): list them, one line each (number, title, duration), ask what to change, and handle the answer with step 8.
- **Back to the moments**: reuse them as below. At step 6, before `extract`, move aside the clip of every moment not kept: `uv run python -m factory retire "<vod>" --except <kept ids>`, the kept ids comma-separated (e.g. `--except 1,3`).
- **Start over**: a new selection; first move every finished clip of this VOD aside with `uv run python -m factory retire "<vod>"`.

Clips moved aside are kept in the `previous` folder next to the clips. On reuse, skip the agent, run `check moments` and go to step 3; `layouts` keeps the layouts already computed for the same windows. On redo, or when there is no `moments.json`:

Dispatch the `clip-selector` agent with `<WD>`, the VOD path, the clip language and, when `<WD>/instructions.txt` exists, the path of that instructions file; nothing else. When it returns, run `uv run python -m factory check moments "<vod>"`. If there are **zero** moments, tell the user no moment cleared the quality bar and stop.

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
- Adding a passage that does not follow the moment ("add the scene at 50:42 before it"): run `factory cover` on the passage first (step 5's rule), leave the moment's window as it is and pass the request to `clip-editor` with the other adjustments: a recipe's spans may lie outside the moment's window, and the render extracts what they need. The framing stays the moment's layout, so tell the streamer when the added passage shows a different scene.
- Before writing any new or moved `start`/`end` (here, a new moment, step 8's bounds), run `uv run python -m factory cover "<vod>" <start> <end>` with the new VOD seconds: it transcribes the part not transcribed yet when the streamer processed only part of the VOD (`covered` = nothing to do). `check moments` refuses a moment outside the transcribed part.
- Time adjustments: edit `start`/`end` in `<WD>/moments.json` and extend/trim `speakers` to match (seconds not covered by any label are subtitled as the streamer), re-run `check moments`. When the streamer widens a moment, the window may go up to 180 s; tell `clip-editor` it must cut it down to ≤ 90 s.
- New moment requested by the streamer ("there is a good moment around 2:28:20"): the local file may be trimmed, so a time can be in the file's reference or the Twitch live's. If the chat is enabled with a non-zero offset (`<WD>/offset.json`, offset = Twitch time − local time) and the streamer did not say which reference they used, ask once ("is that the file time or the Twitch live time?") — unless only one reading falls inside the file, then take it. For a live time, subtract the offset and say so. Without an offset, the time is a file time. Run `uv run python -m factory cover "<vod>" <time − 120> <time + 120>` first (that part may not be transcribed yet), then read the transcript around it, add the moment to `moments.json` with the next id (keep ids chronological only if no clip was rendered yet), then run `factory layouts` and `layout-checker` for that id.
- Layout corrections: edit `<WD>/layouts/<id>.json` (boxes in 1920×1080 source pixels; look at `<WD>/layouts/<id>_debug.png`), or re-dispatch `layout-checker` with the user's remark. Rebuild the page (`factory page`) only if the user wants to see it again.
- Unclear answer → ask once.

*GUI mode*: the app sends either `keep <ids>` (the final selection: go to step 6) or one message holding a whole round of changes: `Changes: [<id>] <request>; [<id>] <request>; [note] <note>. Keeping for now: <ids>.` Each `[<id>]` request is about that moment only; `[note]` is a free message (an answer to your question, a new moment…). Apply every request with the rules above (the moments not listed are kept as they are, never redone), re-run `factory moments`, reply in one or two short plain sentences saying what you changed (no table, no file, command or agent names: the app already shows the new moments, and folds this reply under its "new preview ready" notice; end with a question only when you need an answer before going on), and stop: do not start step 6. The app shows only the kept moments again (plus any you added) and the streamer either asks for another round or validates with `keep`.

The streamer can move a moment's start and end by hand in the app, between rounds and without you. A `Changes:` or `keep` message may end with `Edited by hand since the last round: <ids>.`: read those moments again in `<WD>/moments.json` before converting any time, and never write back a start or end from an earlier turn. On `keep`, tell `clip-editor` that those moments' start and end were set by the streamer: the clip starts and ends exactly there (it may only cut inside them, down to ≤ 90 s when a moment is longer).

## 6. Edit and render

```bash
uv run python -m factory extract "<vod>" --ids <ids>
```

`extract` also records the streamer's preferences (set in the app) for this VOD: every later step of this VOD — the edit, renders, review rounds — follows that copy, and `clip-editor` reads it with `factory prefs`. So never run `extract` in a review round (step 8): it would replace the VOD's preferences with the current ones.

Dispatch `clip-editor` with `<WD>`, the VOD path, the clip language, the instructions file's path when `<WD>/instructions.txt` exists, the validated ids and the user's adjustments verbatim. If its report ends with `FRAME REQUEST: <start>-<end> s — <question>` lines, dispatch `frame-scout` with `<WD>`, the VOD path, the period and the question (one dispatch per request; run them in parallel when independent), then re-dispatch `clip-editor` for the affected ids, with the clip language and the scout's time codes verbatim. `frame-scout` can also be dispatched at any time when the streamer says a clip does not show something ("you can't see the cube"). Then dispatch `subtitle-checker` with `<WD>`, the VOD path, the clip language and the ids: it proofreads the subtitles (Whisper mistakes) and censors words TikTok penalises, writing `<WD>/subs/<id>.json`. Then:

```bash
uv run python -m factory render "<vod>" --ids <ids>
```

If a render fails, route the error (once per id) and render again: a recipe error (spans, zooms, popups) goes back to `clip-editor`; a subtitles error (`subtitles …`, or `sous-titres …` when the factory runs in French) goes back to `subtitle-checker`. Whenever `clip-editor` changes a recipe's spans, re-run `subtitle-checker` for that id before rendering.

*GUI mode*: never run `factory render`; the app renders. After `subtitle-checker`, end your reply with a last line that is exactly `RENDER: <comma-separated ids>` (e.g. `RENDER: 1,3,5`), with nothing after it, and stop. The app then sends a message:
- `Render failed:` followed by the error: route it exactly as the render-failure rules above say (recipe error → `clip-editor`, subtitles error → `subtitle-checker`, re-running `subtitle-checker` after span changes), then end again with a `RENDER:` line listing only the ids to render again.
- `Render done:` followed by the rendered files: go to step 7.

## 7. Report

Give the output folder (the folder of the rendered files), one line per clip (file name, duration, title), the subtitle fixes and censored words reported by `subtitle-checker`. Ask the user for feedback on the clips.

## 8. Review finished clips

Entered by a message about clips that are already rendered: in *GUI mode*, `Clip changes: [<id>] <request>; [<id>] <request>; [note] <note>.` (not `Changes:`, which is step 5); in the terminal, a correction about a rendered clip after step 7, or after choosing to review the finished clips in step 2. Each `[<id>]` request is about that finished clip only; `[note]` is a free message. Clips not named stay exactly as they are. Everything you need is in `<WD>` (`moments.json`, `recipes/<id>.json`, `subs/<id>.json`, `layouts/<id>.json`), so a fresh session can apply a round from the files alone. Read each named clip's recipe before changing anything. The files on disk are the truth: the streamer can edit clips by hand and undo changes between rounds, without you. A round may end with `Edited by hand since the last round: <ids>.`: re-read those clips' files; never rely on an earlier turn for their content. Never run `factory edit` or `factory history`: they are the app's.

**1. Times.** Every time in a request is a time in the rendered clip the streamer watched (0:00 is the clip's first frame, with the cuts already removed), never a VOD time. Convert all the times of the round, for every id, before changing anything:

```bash
uv run python -m factory cliptime "<vod>" <id> <time> [<time> ...]
```

Each line gives the VOD second, the part of the clip it falls in, and whether it sits right at a cut; the last line is the clip length. One time past the clip's end makes the whole command fail: convert the others and ask the streamer about that one. A relative request ("start 3 s earlier", "end 2 s later") moves that boundary by exactly that many VOD seconds, with no rounding to a sentence and no extra context. Never move a boundary the streamer did not ask about.

**2. Route each request by kind** (one clip can get several):
- Start/end, cuts, zooms, hook, chat pop-ups: dispatch `clip-editor` in revision mode with `<WD>`, the VOD path, the clip language, the instructions file's path when it exists, the word `revision`, the ids, each request verbatim and its `cliptime` lines verbatim.
- A wrong or uncensored subtitle word: no agent. Find the word in the output of `factory subs` for that id (the word the streamer quotes, at the converted VOD second), change only that entry of `<WD>/subs/<id>.json` (a `fixes` entry `{"at": <word start>, "text": "<right word>"}`, or add the word's start to `censor`; create the file as `{"moment_id": <id>}` first if it is missing), keep every other entry (including the `streamer` and `voice` lists, which only the app writes: never add, change or remove an entry at a time listed in `streamer`, unless the streamer's request of this round is about that word), then run `check subs`.
- Camera or content framing: edit `<WD>/layouts/<id>.json` as in step 5, or re-dispatch `layout-checker` with `<WD>`, the VOD path, the id and the streamer's remark.
- Post title or description: edit only `post_title` / `post_description` in `<WD>/recipes/<id>.json`, in the clip language, then run `check recipe`. Its files are renamed in 6., after `diff`.
- Something the clip does not show ("you can't see the cube"): dispatch `frame-scout` with `<WD>`, the VOD path, the period in VOD seconds and the question, then `clip-editor` in revision mode as above, adding the scout's time codes verbatim.

```bash
uv run python -m factory subs "<vod>" <id>
uv run python -m factory check subs "<vod>" <id>
uv run python -m factory check recipe "<vod>" <id>
```

**3. Moment bounds.** When the streamer changed a clip's start or end, run `factory cover` on the new bounds first (step 5), then write the new first-span start or last-span end to that moment's `start` / `end` in `<WD>/moments.json`, extend or trim its `speakers` to match (as in step 5), then run `check moments`, so going back to the moments later keeps the change.

**4. Subtitles after a span change.** Whenever a recipe's spans changed, first remove the subtitle edits that point at words the clip no longer shows:

```bash
uv run python -m factory prune-subs "<vod>" <id>
```

Then, if the clip gained seconds (an earlier start, a later end, a shorter cut: what the new spans cover and the old ones did not), dispatch `subtitle-checker` in range mode with `<WD>`, the VOD path, the clip language, the id and one `only <start>-<end>` line per added range, in VOD seconds. Never re-proofread the whole clip.

**5. Check the changes.** Before replying, run this for every changed id (subtitle-only and title-only changes included):

```bash
uv run python -m factory diff "<vod>" <id>
```

It lists every change of the recipe and subtitles since the clip's last render. Each line must come from a request of this round (the subtitle edits `prune-subs` removed and the range-mode fixes on added seconds belong to the span change that caused them). Undo any other change (put back the old value it shows) and run `diff` again, before rendering. `no snapshot: rendered before 0.2.1` means there is nothing to compare with: check against the recipe you read before the round instead.

**6. Reply and render.** For each clip whose only changes this round are its title or description (no other `diff` line), apply them to its files now, without a render (it renames the clip's file; *GUI mode*: it is one of the factory commands this skill gives, so run it yourself); a re-rendered clip takes the new title by itself:

```bash
uv run python -m factory retitle "<vod>" <id>
```

Build the reply from the `diff` output: one or two plain sentences per changed clip, in the user's language, with numbers in clip time and in VOD time (e.g. "Clip 2 now starts 3 s earlier, at 1:02:38 in the VOD; the word at 0:20 now says pain."), and the new title when it changed. No table, no file, command or agent names.
- *GUI mode*: never run `factory render`. End your reply with a last line that is exactly `RENDER: <comma-separated ids>` listing only the clips whose video changes (any change but a title or description), with nothing after it, and stop. When only titles or descriptions changed, write no `RENDER:` line: the app shows the clips again. Route `Render failed:` as in step 6, sending a recipe error back to `clip-editor` in revision mode; a `cannot move … close it` error (or `impossible de déplacer … fermer le fichier` in French) means another program holds the clip file open: dispatch no agent and write no `RENDER:` line, tell the streamer which file to close (a player, a preview, an upload) and to send the round again; after `Render done:` for a round of this step, reply in one short sentence that the clips are updated (the app shows them), not the full step 7 report.
- Terminal: render only the changed clips, then give that short report and ask for more feedback:

```bash
uv run python -m factory render "<vod>" --ids <ids>
```
