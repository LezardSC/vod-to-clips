# Clip review — design

Status: draft for approval (2026-10-27), target version 0.2.1. Companion to `docs/2026-10-21-clip-factory-design.md` (clip behavior) and `docs/2026-10-23-gui-app-design.md` (the app); both stay the source of truth for what this document does not change.

## 1. Intent

Today the streamer can review and adjust the proposed moments as many rounds as they like, but once they validate, the clips are edited and rendered once: the app's last screen only lists file names. Fixing a finished clip means asking Claude in a new message, and small corrections go wrong. "Start a few seconds earlier" comes out too much or too little, a zoom lands on the wrong spot, and one misheard subtitle word is hard to fix without redoing everything.

The streamer wants a **second review round on the finished clips**. They watch the real renders (cuts, zooms, subtitles, hook, chat pop-ups), write per-clip corrections in plain words, and get back only those clips, changed exactly as asked. They can do as many rounds as they need.

Why now: it is the main friction left after a run. A clip that is 90 % right is either posted as is or costs a frustrating back-and-forth.

## 2. Goals, non-goals, anti-goals

### Goals

- After a render, the app shows a **clip review screen**: each rendered clip playable at full quality, with a free-text request box per clip, sent as one round of changes, like the moment review screen.
- A correction is a **minimal edit of the existing clip**. Only the clips with a request are changed and re-rendered, and only in what was asked. Boundaries, cuts, zooms, subtitles, pop-ups and hook not mentioned stay identical.
- Times the streamer gives are **times in the rendered clip they watched** (after cuts). They are converted to VOD time by a factory command, never computed by the agent in its head.
- After each round Claude says **exactly what changed, with numbers** ("clip 3 now starts 3 s earlier, at 1:02:07; the zoom at 0:12 is now on your face").
- **Reopening a VOD** already worked on offers three choices (§4).
- When a clip file is replaced, the **previous version is kept** in the output folder (§6).
- The terminal `/clips` flow gets the same corrections after its report ("clip 2: start 3 s earlier").

### Non-goals (this version)

- Direct manipulation on the page (dragging a start point, moving a zoom box, editing a subtitle word inline). Wanted later; this design must not block it (§9).
- An undo button in the app. Old versions sitting in the folder is enough (decided by the streamer).
- Comparing versions side by side.

### Anti-goals (failure even if it works)

- A correction that regenerates the clip from scratch, so things the streamer did not ask about change (another cut, other zoom times, re-proofread subtitles, a new hook).
- Time corrections still landing "too much or not enough".
- Losing a clip version the streamer might have preferred.
- Re-rendering clips nobody commented on.

## 3. The clip review screen (app)

Replaces today's `done` screen after a successful render; a failed render keeps today's failure path.

- One card per rendered clip: clip number, post title, duration, the MP4 playable in the page (`convertFileSrc`, as the moment previews do), and a free-text request box.
- The post title and description are shown with the clip, so the streamer can ask to change them from the same box.
- One "Send changes" action sends the whole round, then a "Finished" action ends the review and shows the output folder (today's "Open folder" / "New VOD" buttons stay available).
- While Claude and the render work, the app shows the usual progress and then the review screen again with the updated clips. Claude's short reply (what changed) is shown as on the moment review screen ("new preview ready" notice with the reply folded under it).
- A clip that was not re-rendered in the round shows unchanged. A replaced clip must not play a cached old file.

Message to Claude, mirroring the moment round (`app/src/screens/validate.ts`):

```text
Clip changes: [<id>] <request>; [<id>] <request>; [note] <note>.
```

`[note]` is a free message, as in the moment round. The exact wording is the builder's, but it must be distinguishable from the moment-round `Changes:` message so the skill knows which step it is in.

## 4. Reopening a VOD already worked on

Today, when the work dir already has moments, Claude asks in chat whether to reuse or redo them (`pipeline.rs`, skill step 2). Instead, **the app asks before Claude starts**, with up to three choices:

1. **Review the finished clips.** Only offered when clips were rendered for this VOD and their files still exist. Goes straight to the clip review screen (§3) with those clips.
2. **Back to the moment preview.** Reuse `moments.json` (with earlier adjustments) and go to the moment review screen. Validating there re-edits the kept moments **from scratch**: a new recipe and subtitle pass, and the old clip files are replaced, with the previous versions kept per §6. The streamer chose to go back a step.
3. **Start over.** A new selection that overwrites `moments.json`. Preparation (transcription, chat) stays cached.

**Old clips when moments are picked again** (decided by the streamer): ids restart at 1 on a new selection, so an old clip 3 and a new clip 3 are different moments. On choice 3, all of this VOD's rendered clips move to `previous/` (versioned per §6) and the record of rendered clips is reset, so the review screen only shows the new run. On choice 2, the clip of any moment not kept at validation also moves to `previous/` and leaves the record and the review screen. A kept moment's old clip is replaced as a normal new version.

The skill no longer asks the reuse/redo question in GUI mode; the app passes the choice in its start prompt. The terminal flow keeps asking in chat, extended to the same three options when clips exist.

**VODs rendered before 0.2.1** have no record. When it is missing, the record is rebuilt from `recipes/<id>.json` and the clips folder: a clip counts as rendered when `<NN>_<slug of post_title>.mp4` exists in the VOD's output folder. *(Our call: the success criterion is on a VOD that is already rendered.)*

This needs a per-VOD **record of rendered clips** that survives app restarts: for each id, the current output file (and its `.txt`, `_safezone.png`), stored in the work dir (e.g. `<WD>/rendered.json`, written by `factory render`). *(Our call: the work dir is where the rest of the per-VOD state lives.)* Choice 1 also needs to resume or rebuild Claude's context for that VOD: the app already saves a session per work dir (`load_session`). If that session cannot be resumed, a fresh session given the work dir must be able to do corrections from the files alone.

## 5. Applying a correction (skill, agents, factory)

New skill step after the report (step 7), entered by the `Clip changes:` message in GUI mode, or a correction about a rendered clip in the terminal.

### 5.1 Clip time → VOD time

A new factory command converts times in a rendered clip to VOD times using the clip's recipe (spans, cuts), e.g.

```text
uv run python -m factory cliptime "<vod>" <id> <t> [<t> ...]
```

printing, per time, the VOD second, which span it falls in, and whether it sits right at a cut. *(Our call; name and output format are the builder's.)* The skill and agents use it for every time the streamer gives about a rendered clip. "Start 3 s earlier" is relative: it moves the first span's start by exactly 3 s of VOD time, with no "context" rounding.

A start or end change is also written back to the moment's `start`/`end` in `moments.json` (with `speakers` extended or trimmed as in skill step 5), so that going back to the moment preview (§4 choice 2) does not lose it, and added seconds get speaker labels for subtitle colouring. *(Our call.)*

### 5.2 Routing per kind of request

| Request | Changes | Re-render |
|---|---|---|
| Start/end, cuts, zooms, hook, chat pop-ups | the existing recipe (`clip-editor` in a **revision mode**: start from the current recipe, change only what is asked, keep everything else byte-identical where possible) | yes |
| A wrong or uncensored subtitle word | that word only in `<WD>/subs/<id>.json`, with no full re-proofread | yes |
| Camera / content framing | `<WD>/layouts/<id>.json` (as in skill step 5) or `layout-checker` with the remark | yes |
| Post title or description | the recipe's `post_title` / `post_description` and the `.txt` | **no** video re-render, but see §6 for file names |
| Something the clip does not show ("you can't see the cube") | `frame-scout` as today, then revision | yes |

When a revision changes spans, subtitles for the new seconds need checking: `subtitle-checker` runs **only on the added time range**, and fixes and censoring already in `subs/<id>.json` for the unchanged range are kept. *(Our call: this follows the "change only what was asked" rule.)*

A minimal-change rule is enforced by the skill, not just requested of the agent: after a revision, a factory check compares the old and new recipe and lists every field that changed. Claude's reply to the streamer is built from that list, so an unasked change shows up in the reply instead of hiding. *(Our call.)*

### 5.3 Reply

One or two plain sentences per changed clip, with numbers: new start/end in VOD time and the shift, zoom times, the word fixed. No command, file or agent names (GUI rules unchanged). Then the app renders only the listed ids (`RENDER: <ids>` as today), or nothing for a title-only change.

## 6. Output files and previous versions

- The current version of a clip keeps the normal output name in the clips folder (`<NN>_<slug of post title>.mp4`, `.txt`, `_safezone.png`), so posting works as before.
- Before a clip is replaced (re-render, title change, or re-edit from choice 2 in §4), its current files move to a `previous/` subfolder of the same output folder with a version number: `previous/03_<slug>.v1.mp4`, `.v1.txt`, `.v1_safezone.png`, then `v2`… All versions are kept. The number is the next free one for that exact file name, so two VODs of the same date sharing the folder, or a title change, can never overwrite an older version. *(Our call.)*
- The file name depends on the post title, so a title change renames the current file: the old name still goes to `previous/` and the record of rendered clips (§4) is updated. Files are matched by clip id, not by name.
- Nothing else in the output folder is touched.

## 7. Terminal flow

After step 7's report, a message about a rendered clip ("clip 2: start 3 s earlier, the subtitle at 0:20 says pin, it's pain") goes through §5 and `factory render --ids` for those ids only, then a short report of what changed. Reopening a VOD with rendered clips asks the three-way question of §4 in chat.

## 8. Testing

- Factory: time conversion across cuts (before, inside, after each span, at a cut boundary); versioning (first replace, repeated replaces, title change, missing old file); recipe diff check; record of rendered clips.
- App: review screen in the demo environment (`npm run demo` with a dev-bar scenario for a correction round), the three-way reopen choice, no stale video after a re-render.
- Pipeline (`pipeline.rs` tests with the scripted Claude): a correction round re-renders only listed ids; a title-only change renders nothing; reopening with rendered clips offers the choices.
- Skill/agents: a manual run on a real VOD: "start 3 s earlier" moves the start by 3 s exactly; a one-word subtitle fix changes one word; nothing else in the recipe changes.

## 9. Left to the builder

- Screen layout and wording of the review screen and the reopen choice (minimal and functional, like the rest of the app), in English and French.
- Command names and output formats (`cliptime`, recipe diff, rendered record).
- How `clip-editor`'s revision mode is expressed (a mode in the same agent prompt or a separate short prompt), within the minimal-change rule.
- How the app resumes or rebuilds Claude's context when reopening on choice 1.
- Keep the request-per-clip model separate from the message format, so direct controls (drag a start point, move a zoom box) can later produce the same structured changes without Claude.

## 10. Success criterion

On a real VOD already rendered: reopen it in the app, choose "Review the finished clips", ask "start 3 s earlier" on one clip, move one zoom, and fix one subtitle word on another. In one round, exactly those two clips are re-rendered. The start moved by 3 s (±1 frame), the other recipe fields are unchanged, the old versions are in `previous/`, and Claude's reply names each change with its numbers.
