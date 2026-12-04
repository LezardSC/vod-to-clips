# VOD to Clips — Design

Date: 2026-10-21
Status: approved by the streamer (2026-10-21)
Language note *(updated 2026-10-26, open-source work)*: the streamer speaks French or English, set by the language setting (`FACTORY_LANG` / `--lang en|fr`, English by default); `prepare` records it per VOD and all clip content (subtitles, hooks, titles, descriptions) is in that recorded language. This doc was first written for a French streamer, so its examples are French. Specs, plans and agent instructions are written in English. The tool's own messages are in English by default and in French when the language setting is French (`FACTORY_LANG=fr`, `/clips … --lang fr`).

## 1. Intent

The streamer runs Twitch lives of several kinds: **watch parties** (watching a series/cartoon while reacting live, e.g. *Les Mystérieuses Cités d'or*), **reacts** (reacting to a single video or show, similar to a watch party), **let's plays** (video games), and **just chatting** (talking face to camera). They want to promote the channel on TikTok / Instagram Reels with short vertical clips cut from their VODs, **without doing the scouting and editing by hand**.

The factory is a Claude Code command (`/clips`) living in `~/vod-to-clips`. Given a VOD, it proposes a list of strong moments, the streamer validates, and it delivers edited clips ready to post.

Later, if the proposals prove trustworthy, the streamer may consider skipping validation — **not in this version**.

## 2. Goals, non-goals, anti-goals

### Goals

- Automatically find the best moments of a VOD (typically 2–3 h, any stream type).
- Propose a list to validate, then edit only the validated moments.
- Vertical 1080×1920 clips, **90 s maximum**, no minimum. A moment window the streamer widens may reach 180 s; the recipe's cuts bring the clip back under 90 s.
- **Quality over quantity, no quota**: a 3 h VOD may yield one moment, 20 minutes may yield five. Propose only what clears the quality bar, possibly zero.
- No paid services besides the Claude subscription: everything runs locally (ffmpeg, local Whisper, TwitchDownloader).
- **No Opus in routine runs**: Sonnet for judgment, Haiku only if a cheap pre-pass helps, scripts for everything else.

### Non-goals

- Auto-posting to TikTok / Instagram.
- Music, sound effects, animated emojis, fancy transitions.
- Copyright handling of the watched content (the streamer takes responsibility; do not filter or shrink content for this reason).

### Anti-goals (failure even if it "works")

- A clip without context: we see the streamer laugh without knowing why. **Context before the reaction is mandatory.**
- Too many or harsh cuts that sound unpleasant.
- Subtitles hidden by the TikTok UI (description at the bottom, buttons on the right).
- The streamer appearing twice on screen (their camera overlay left inside the content crop), or the chat overlay dominating the content area.
- Padding the list with weak moments to look productive.
- An AI agent manipulating video directly instead of producing decisions that scripts apply.

## 3. What makes a good moment

From the streamer:

1. **The joke pause**: they pause the content and tell a joke/story. Signal: content audio stops, only their voice remains for a while.
2. **The big reaction**: something funny on screen, they react loudly. Signals: voice volume spike, laughter, often a chat burst right after ("ahahah", "mdr", emotes).
3. **The personal moment**: an anecdote, opening up about their life, a story worth hearing on its own. Mostly visible **in the transcript**, not in the audio signal — calm, long monologue with personal content.

Also applicable to let's plays (fails, wins, rage, funny commentary) and just chatting (mostly categories 1 and 3).

A clip = **context → reaction / joke / story → punchline or natural end**, then stop.

## 4. Environment and data (observed)

- Machine: WSL2 Linux, RTX 5080 16 GB (visible via `nvidia-smi`, driver 610.88), 24 cores, 30 GB RAM. ffmpeg/ffprobe installed (with `drawtext`, `ass`/`subtitles`). `python3` present, **pip absent**.
- Python dependencies go in a **venv inside `~/vod-to-clips`**. Installing **uv** is allowed.
- **Stay in WSL** (decided): Windows .exe files run directly from WSL.
- Raw VODs: local files recorded by the streaming software (e.g. OBS), named `YYYY-MM-DD_HH-MM-SS.mp4`, 2–19 GB. **One live = one file** (confirmed).
- TwitchDownloader CLI: `<path to>/TwitchDownloaderCLI.exe` (1.56.5, Windows x64). Tested from WSL: `chatdownload --id <id> -o <Windows path from wslpath -w>` works (787 messages in seconds). JSON has `comments[].content_offset_seconds`, `comments[].message.body`, `comments[].commenter.name`, `video.length`. Bot messages must be filtered (welcome/"first" bot, automatic announcements).
- Twitch VODs expire after a few weeks: chat must be fetched soon after the live.
- Font: Impact available at `/mnt/c/Windows/Fonts/impact.ttf`.

**Test VOD**: a ~3 h watch-party VOD of the owner's channel (kept private), with its Twitch link.

- 2 h 00 (7209 s), H.264 1920×1080 60 fps, **single stereo audio track** (voice + content mixed).
- Trimmed in Premiere (start and end cut) from a 2 h 54 live (10474 s). Offset measured by matching on-screen chat messages: **≈ 2311 s** (Twitch = local + ~2311 s, ±15 s).
- Layout in this VOD (1920×1080): camera top-right with rounded corners ≈ `x=1474–1906, y=24–276` (clean crop `crop=424:244:1478:30`); content 4:3 centered with black bars (≈ `x=240–1680`); chat overlay under the camera, **spilling over the right side of the content**. Camera resolution is low (~430×250), slightly soft when enlarged — accepted for now.

## 5. Layouts vary — must be detected, not hardcoded

The streamer's on-screen arrangement **changes**:

- Camera usually top-right but **can move** (e.g. to avoid hiding something in a react).
- Chat overlay can move too, but is generally in a corner near the camera.
- Some streams are **face-cam only** (just chatting: camera full screen, nothing else).
- Content can be 4:3 cartoon, 16:9 video, or a game.

Therefore the render step works from a **per-clip layout description**: camera rectangle, content rectangle, regions to exclude (chat, duplicate camera), and a scene type. This description is produced automatically for each clip (sampling frames within the clip — the layout can differ between clips of the same VOD), and **shown on the validation page as a rendered still** so the streamer can catch mistakes and correct in chat. How to detect it is left to the builder (suggestions: face detection to find the camera, rectangle/edge detection around it, Sonnet vision on a thumbnail to classify the scene and sanity-check boxes).

Vertical templates by scene type:

- **Camera + content** (watch party, react, let's play) — **layout B, chosen and validated by the streamer**: camera on top, full width (1080 wide, ≈620 tall); content below, **center-cropped to fill** the rest (≈1080×1300), excluding camera/chat overlay regions. In the test VOD mockup: `crop=896:1080:512:0` scaled to 1080×1302. Crop position inside the content may be adjusted per clip if the action is off-center (builder's call).
- **Face-cam only** (just chatting): full-height vertical crop centered on the face (smooth tracking if they move).

## 6. OBS improvements for future lives

Explained to the streamer; the factory must **work with or without** them:

- **Separate mic track**: Advanced output mode, recording tracks 1+2, mic on tracks 1 and 2, everything else on track 1 only. Track 1 = mix, track 2 = voice only.
- Optional: **Source Record** plugin to record the webcam separately at full quality.

If track 2 exists, use it for "streamer voice" transcription and speaking detection. Otherwise, work on the mix.

## 7. Usage

```text
/clips <VOD path> [Twitch VOD link] [offset seconds]
```

- The path may be given Windows-style (`c:/vods/...`); the factory converts it (`/mnt/c/...`).
- The Twitch link is **optional**: without it, no chat; audio and transcript only.
- The manual offset is optional, for when automatic alignment fails.

Flow:

1. Automatic preparation (no interaction).
2. A **validation page** opens in the browser.
3. The streamer answers **in Claude** in natural language ("keep 1, 3, 5; start 3 ten seconds earlier; on 2 the camera is wrong, it's bottom-left").
4. Only validated moments are edited.
5. Delivery to `d:/clips/<VOD date>/` *(Claude's call, proposed and not contested)*: MP4 files + one text file per clip with title and suggested post description.
6. *(2026-10-27)* A second review round on the finished clips (step 9 below).
7. *(2026-11-02)* **Preferences** set in the app (subtitle look, cam side and height, zooms, cuts, pop-ups, hook) apply to every clip edited afterwards: see `docs/2026-11-02-preferences-design.md`.

## 8. Architecture

Principle: **scripts for everything mechanical, agents only where judgment is needed.** Agents produce decision files (JSON); scripts apply them.

### Step 1 — Preparation (scripts)

- Extract audio (16 kHz mono WAV for Whisper; voice track if available).
- **Transcription**: faster-whisper (large-v3, GPU), in the VOD's language (see the language note), **word-level** timestamps. Note: RTX 5080 (Blackwell) needs recent CUDA/ctranslate2/PyTorch builds. Fallback if GPU fails: CPU large-v3 int8 (slower, same accuracy) rather than a smaller model.
- **Loudness**: per-second (or finer) level via ffmpeg.
- **Chat** (if link): TwitchDownloader → JSON, bots filtered.
- **Chat ↔ local alignment**: download the Twitch VOD's audio only (TwitchDownloader `videodownload`, audio-only quality) and cross-correlate with local audio to get the exact offset. Must handle offset ≈ 0 (normal raw VOD) and a large offset (trimmed file like the test VOD). If the correlation peak is not clear-cut (or the VOD expired), continue **without chat** and say so, unless a manual offset was given.
- Everything merged into a **timeline** readable by an agent (e.g. windows of a few tens of seconds with text, loudness, chat activity).
- Intermediate results cached per VOD: re-running `/clips` does not redo transcription. Only `prepare` creates a VOD's cache; the other factory commands refuse a VOD that has none.
- *(2026-12-03, 0.5.1)* **First instructions and a processing range.** The app's start screen takes free-text instructions for the agents and an optional part of the file (`prepare --from/--to`, file seconds). Only that part is transcribed (the `transcribe` meta records the transcribed `intervals`) and only it is in the hints and the timeline (`state.json` `selection`); the instructions go to `<WD>/instructions.txt`, read by the skill and handed to `clip-selector` and `clip-editor`. Instructions steer which good moments are preferred and never lower the quality bar. A wider range later transcribes only the missing pieces and merges them (words already there are never redone: subtitle edits point at them); a moment that leaves the transcribed part gets its piece transcribed on the fly (`factory cover`, also run by hand trims). Empty fields on reopen keep the earlier choice.

### Step 2 — Signal hints (scripts)

- Chat bursts (laughs, emotes, message rate).
- Loudness / laughter spikes.
- With the voice track: long streamer-only speech while content is silent (joke pause).
- These are **hints**, not a gate: personal moments (category 3) often produce no signal.

### Step 3 — Selection (Sonnet agent)

- Reads the **whole timeline** (in overlapping chunks if needed), using the hints to focus, so that transcript-only moments (anecdotes, personal stories) are found too.
- Keeps only moments that clear the quality bar; **no target count**, zero is a valid answer.
- Sets start (with context) and end (right after the punchline / natural end), ≤ 90 s. If context + payoff exceed 90 s, shorten the context (within the 2–3 cut limit); if it still does not fit, drop the moment.
- Without a voice track, labels each transcript segment as **streamer** or **content** (characters, video, game); this label is consumed by the subtitle script. A local voice-fingerprint model may be added if labeling proves insufficient. Some subtitle errors are accepted on mix-only VODs.
- Outputs per moment: start, end, moment type, one-line summary, proposed hook, transcript excerpt, reason for choosing it, segment labels.
- Selection is cached like preparation: if `moments.json` already exists for the VOD, the streamer is asked whether to reuse it or redo the selection (which overwrites it), so a re-run does not cost another Sonnet pass.

### Step 4 — Layout detection (scripts + optional Sonnet vision)

- Per selected moment, produce the layout description of section 5.

### Step 5 — Validation page (script)

- Local HTML page opened in the browser. Per moment: a **low-quality video preview**, a **still of the vertical layout as it will be rendered**, time and duration (both the file time and the Twitch live time when the chat offset is non-zero, so a time the streamer gives can be matched to either reference), summary, hook, transcript excerpt.
- Validation happens in Claude (no form needed).

### Step 6 — Extraction (script)

- Extract each validated moment with a few seconds of margin on each side.
- *(2026-11-02)* `extract` also copies the streamer's current preferences into `<WD>/preferences.json`: every later step of the VOD (recipe, render, review rounds) follows that copy (`docs/2026-11-02-preferences-design.md`).

### Step 7 — Edit recipe (Sonnet agent)

Per clip, a JSON recipe:

- exact in/out points;
- **cuts**: only when the action happens in two parts (remove the gap) or the streamer searches for words for a long time. **2–3 cuts max per clip.**
- **zooms** on the camera during big reactions;
- hook/title shown at the start;
- chat messages to pop up (which message, when, how long) when the clip plays off a viewer's message;
- post title and description.
- *(2026-11-02)* The editing preferences (`factory prefs`) override these defaults (no zooms, no cuts, dead time, number of zooms, no pop-ups, no hook); `check recipe` enforces them unless the clip's `waived` list records that the streamer explicitly asked otherwise.

### Step 8 — Render (ffmpeg script)

- Layout per section 5, from the clip's layout description.
- **Subtitles**: the streamer's voice **and** the watched content's speech (cartoon, video), the content's with a different highlight colour (`SUB_HIGHLIGHT_CONTENT`) *(changed on 2026-10-22: with streamer-only subtitles a clip opening on the cartoon had no subtitles for its first seconds, which the streamer read as a bug)*; word-by-word style (current word highlighted), bold white font with black outline; placed with the middle of the line at **60 % of the height from the bottom** (bottom of the line at y=820 of 1920; raised after the first acceptance run, and again on 2026-10-27 at the streamer's request), slightly left of center, **outside TikTok UI zones** (bottom ≈ 440 px, right strip ≈ 140 px from y≈820 down).
- **Zoom**: instant cut (no ramp) to the camera **full screen** — a full-height 9:16 slice of the cam around the face, covering the content too — held during the reaction, then instant cut back. When the streamer reacts big, they matter more than the content (streamer's feedback after the first run; progressive, small zooms were useless). In a face-cam scene (the whole picture already is the camera) the zoom is an instant cut to a tight 9:16 crop on the face (about two face heights tall). A content-only scene has no camera: a recipe with zooms is rejected at `check recipe` (and at render).
- **Cuts**: short audio crossfade (a few tens of ms) at each cut. No cut for pauses under ~3 s or in the middle of a continuous action.
- **Subtitle proofreading and censoring** (streamer's rules, every session): a `subtitle-checker` agent (Sonnet) reads the words each clip will show and (1) fixes Whisper mishearings that make no sense in the clip's language — never "fixing" neologisms, slang or names; when in doubt, leave it — and (2) censors words TikTok penalises (e.g. "violer" → "v*****", first letter kept). A small list of always-censored words lives in `factory/config.py` (`CENSOR_PATTERNS`). Output `<WD>/subs/<id>.json`, applied by the renderer.
- **Elisions are never split** *(2026-10-23)*: the renderer glues Whisper's sub-word tokens (" j" + "'ai", "peut" + "-être") and any elided word ending in an apostrophe ("l'") to the following word before building lines, so a viewer reading word by word never sees "l'" alone. `subtitle-checker` fixes obey the same rule.
- **Frame scout** *(2026-10-23)*: `clip-editor` cannot see the video, so a clip could miss the thing the streamer talks about (the golden cube in clip 7 of 2026-10-22). `factory frames <vod> <start> <end> [--every 3]` writes labelled contact sheets (one frame every 3 s, 12 tiles per sheet) under `<WD>/frames/`. The `frame-scout` agent (Sonnet) reads them for a given period and question and returns time codes, so no agent analyses the whole VOD. Subagents cannot spawn agents: `clip-editor` ends its report with `FRAME REQUEST: <start>-<end> s — <question>` lines and the `/clips` skill dispatches `frame-scout`, then calls `clip-editor` again with the answer.
- **Factory commands only** *(2026-10-27)*: the app allows only `uv run python -m factory ...` in its headless session, so a `cd`, a `jq` or a `python -c` was denied and stopped the run (no layouts before the first preview, no recipe after validation). The skill and every agent run factory commands alone and as written, and read the transcript over a period with `factory words <vod> <start> <end>` (one sentence per line, `[start-end]` then `start:word`). An edit turn that ends without rendering fails with Claude's last message as detail, instead of showing the moments again.
- **Chat message pop-ups**: when the streamer reads or reacts to a viewer's message, the edit recipe may request showing that message briefly (Twitch-style bubble: display name in the viewer's color, badges, text, emotes; quick fade in and out (≈ 0.08 s), shown for a few seconds). Rendered locally from the downloaded chat JSON (`commenter.display_name`, `message.user_color`, `message.user_badges`, `message.fragments[].emoticon.emoticon_id`; emote/badge images fetched from Twitch's public CDN and cached) — no external site. Placed in the content area, clear of subtitles and TikTok UI zones: the real height of the hook and of the bubble is measured first, and either is moved above/below the subtitle band (or scaled down if nothing fits); the hook is centred left of the right-hand button strip. Only available when chat was fetched.
- Export 1080×1920, H.264 + AAC, TikTok/Reels-friendly.
- **Check**: for each rendered clip, a still with the TikTok safe-zone overlay is produced for quick review.

### Step 9 — Clip review *(2026-10-27)*

After the render the streamer watches the real clips and sends per-clip corrections in plain words, as many rounds as needed (skill step 8, entered by a `Clip changes:` message or a correction in the terminal).

- **Minimal edit**: only clips with a request change, only in what was asked. `clip-editor` runs in a revision mode (current recipe in, everything not mentioned kept as is); a subtitle word fix touches that word only in `subs/<id>.json`; `subtitle-checker` only sees the added time range; a title change re-renders no video.
- **Times**: times given about a rendered clip are clip time (after cuts); `factory cliptime <vod> <id> <t>...` converts them to VOD time, never the agent. A start/end change is written back to `moments.json`.
- **Check**: `factory diff <id>` lists every recipe field that changed; the reply to the streamer (with numbers) is built from it. `factory retitle <id>` applies a title change (renames the mp4; title and description stay in the recipe: since 0.4.1 no `.txt` is published, nor the safe-zone image, which stays in `render/<id>/safezone.png` for the agents), `factory prune-subs <id>` drops subtitle words outside the new spans.
- **Previous versions**: before a clip file is replaced, its `.mp4` moves to `previous/<NN>_<slug>.v<n>.*` in the same output folder (next free `n`, nothing is ever overwritten). `<WD>/rendered.json` records the current files per clip id (rebuilt from recipes and the output folder for older VODs); `factory clips` lists them and `factory retire [--except ids]` moves clips of dropped moments to `previous/`.
- **Manual edits and undo (0.5.0, `docs/2026-11-02-manual-edits-design.md`)**: the streamer can trim a clip's start/end, fix, censor or drop subtitle words and change the hook, title or description in the app, without an agent (`factory edit`); each change re-renders the clip and can be undone. `subs/<id>.json` has a `streamer` list (start times of words edited by hand, written only by the app) that agents never change. The undo history lives in `<WD>/history/<id>/<n>/`; during a review the replaced clip waits there instead of `previous/`, and `factory history finish` (on "Finished", a new VOD, app exit or reopening) moves only the pre-review version of each changed clip to `previous/` and deletes the in-between ones. The app snapshots every clip before an agent round and prunes after, and appends ` Edited by hand since the last round: <ids>.` to the `Clip changes:` message so the agents re-read those files. Agents never run `factory edit` or `factory history`.
- **Reopening a VOD** with finished clips offers: review the finished clips, back to the moment preview (re-edits the kept moments from scratch), or start over (a new selection; old clips move to `previous/`). The skill receives the choice as `--start clips|moments|new`.

## 9. Model choice

| Task | Who |
| --- | --- |
| Preparation, hints, extraction, render, validation page | Scripts (no LLM) |
| Moment selection, segment labeling | Sonnet |
| Layout sanity check / scene type (if needed) | Sonnet (vision) |
| Edit recipe, hooks, descriptions | Sonnet |
| Optional pre-pass | Haiku |
| Designing the factory | Opus (once, now) |

## 10. Left to the builder

- Script language (Python recommended, venv in the project via uv), project folder structure and cache layout.
- Exact timeline format and decision JSON schemas.
- Hint thresholds and chunking strategy for selection.
- Layout detection method (section 5).
- Subtitle implementation (ASS via libass recommended) and zoom implementation.
- How `/clips` orchestrates agents (Claude Code skill + subagents with `model: sonnet`).

## 11. Success criterion on the test VOD

`/clips` run on the test VOD with its Twitch link produces a list of moments the streamer finds relevant (joke pauses, big reactions, possibly personal moments), with correct layout stills, then edited clips in layout B with context, readable subtitles outside TikTok zones, sober zooms and cuts.
