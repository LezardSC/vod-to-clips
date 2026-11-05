# Manual edits (0.5.0) — Design

Date: 2026-11-02
Status: approved; implemented on branch feat/manual-edits
Parent spec: `docs/2026-10-21-clip-factory-design.md` (update its step 9 "Clip review" and skill step 8 when this ships).
Related: `docs/2026-11-02-preferences-design.md` (0.4.0, which named this project "personal adjustments").

## 1. Intent

After the render, the streamer reviews the finished clips and asks for corrections in plain words; an agent applies
them. For the small corrections that come up most, this wastes tokens and time on something trivial: the agent
only rewrites one number or one word in a JSON file and the factory re-renders.

0.5.0 lets the streamer make those small corrections **themselves, in the review screen, without any agent**. A manual
edit writes the same files the agents write (`recipes/<id>.json`, `subs/<id>.json`, `moments.json`), validated by the
same schemas, and re-renders the clip with the same `render_clip`. It costs no tokens.

The corrections the streamer named as the ones they actually make (2026-11-02):

1. Make a clip a little shorter or longer, **at the start or the end**, thought of **in seconds** ("half a second
   more to finish the sentence").
2. Fix a word Whisper misheard.
3. Censor a word the automatic censoring missed.
4. Add a word Whisper missed.

## 2. Goals, non-goals, anti-goals

### Goals

- On each clip card of the review screen: trim the start and the end, fix / censor / remove / add subtitle words,
  edit the hook text, the post title and the description, and **undo** the last change — all without Claude.
- Each manual change renders **right away** (no batching button), and the card shows the result.
- **Undo** goes back one change per click, for manual changes **and** for changes applied by the agent.
- Asking the agent for bigger changes stays on the same card, as today.

### Non-goals

- Moving or adding a cut, adding or editing zooms, choosing chat pop-ups: they need a real timeline editor; they stay
  with the agent in 0.5.0. (Removing an existing zoom or pop-up is also left out: the streamer did not ask for it.)
- Changing the layout (cam / content boxes) of a clip by hand.
- Re-proofreading (with `subtitle-checker`) the words a manual extension adds: the streamer sees them and can fix them.
- Undo across app sessions: the history lasts until the streamer clicks "Finished" or closes the app.
- Terminal `/clips` usage: the streamer uses the app only.

### Anti-goals

- **Losing what the streamer typed**: switching tabs, a render, or an agent round must never drop a half-written
  agent request or a word being retyped.
- **The agent undoing the streamer's manual edits** without being asked: a later agent round starts from the files on
  disk (manual edits included), and `subtitle-checker` never changes a word the streamer fixed or censored by hand.
- **Five renders for five clicks**: rapid trim clicks render once.
- Any token spent by a manual edit.

## 3. The clip card (review screen)

Chosen by the streamer on 2026-11-02 (layout "B", with tabs), replacing today's card in `app/src/screens/review.ts`.

```
3. Il rage quit en direct — 42.0 s                         [Undo]
┌──────────┐  [ Trim ] [ Subtitles ] [ Text ] [ Ask the agent ]
│          │  ┌──────────────────────────────────────────────┐
│  video   │  │ (content of the selected tab)                │
│  9:16    │  │                                              │
│          │  └──────────────────────────────────────────────┘
└──────────┘
```

- **Tabs** switch what is shown, never what is stored: every tab keeps its state per clip (text being typed, the
  selected word) until it is applied, sent or cancelled. The streamer's explicit requirement.
- **Trim**: two rows, *Start* and *End*, each with `−0.5  −0.1  +0.1  +0.5` buttons (seconds). On both rows "−" makes
  the clip shorter and "+" longer: "−" on Start means it starts later, "−" on End that it ends earlier. A sentence above the buttons says so (the validation screen has no tab name to explain them). The new length shows immediately
  ("42.0 s → 42.5 s"). The render starts about **1 s after the last click** (debounce), once for the whole burst.
  *(Step sizes and the debounce are my calls; the streamer agreed.)*
- **Subtitles**: the words the clip shows, in order, **as they are rendered** (after the agent's and the streamer's
  fixes, censoring and glued elisions), each word clickable; fixed words and censored words are marked (e.g. green and
  red). Clicking a word opens a small box: **retype** it, **censor** it (or uncensor a word censored by hand or by the
  agent; the automatic list in `CENSOR_PATTERNS` cannot be undone this way), **remove** it, or **add a word after**
  it. An *add before* on the first word covers the start. Applying the box **queues** the edit (the word is marked, nothing renders): "Apply subtitle changes (N)" sends the whole queue as one `{"op":"words","edits":[…]}` edit (applied in order, subs file written once, one render, one undo step; any refused edit refuses the batch), "Discard" drops it. While edits are queued the card's other edits, Undo, Send and Finished are disabled (#28).
- **Text** *(my call, agreed)*: hook text (re-renders the video), post title and description (no re-render:
  `factory retitle`, as today).
- **Ask the agent**: today's textarea, unchanged; the round's "Send changes" button and the note field stay at the
  bottom of the screen and still collect every clip's request in one `Clip changes:` message.
- **Undo** sits on the card, outside the tabs: disabled when the clip has no history.
- While a clip renders, its card shows "rendering…" and its edit controls are disabled; other clips stay editable.
  When the render ends the video reloads (the existing `?v=` cache-buster and `releaseVideos` apply: a video held open
  by the WebView cannot be replaced).
- While an agent round runs, all manual controls are disabled (today's `setBusy`), and the round's send button is
  disabled while any manual render runs.
- All new strings in English and French (`app/src/i18n.ts`).

## 4. What each edit writes

Every edit goes through the factory (Python): the app never writes the JSON itself.

| Edit | Files changed | Render |
|---|---|---|
| Start ±Δ | `spans[0].start` in the recipe, `start` in `moments.json` if that span overlaps the moment's window | yes |
| End ±Δ | `spans[-1].end` in the recipe, `end` in `moments.json` if that span overlaps the moment's window | yes |
| Retype a word | `fixes` in `subs/<id>.json` (`at` = the word's start) | yes |
| Censor / uncensor | `censor` in `subs/<id>.json` | yes |
| Streamer / media voice of a word (highlight colour, issue #27) | `voice` in `subs/<id>.json` (`{at, voice}`), wins over the moment's speaker labels; refused with a mic track | yes |
| Remove a word | `drop` in `subs/<id>.json` | yes |
| Add a word after W | a fix on W whose text is `"W new"` (before the first word: a fix `"new W"`) | yes |
| Hook text | `hook` in the recipe | yes |
| Title / description | `post_title` / `post_description` in the recipe | no (`retitle`) |

- **Adding a word needs no schema change**: it is stored as a fix on the neighbouring word, the way the agent already
  merges words; the added word's timing is its neighbour's. If W already has a fix, the new word is appended to that
  fix's text.
- **Trim rules**: the result must validate as a `Recipe` (≤ `MAX_CLIP_SECONDS`, spans ordered). A start that would pass
  the end of the first kept span, or an end before the start of the last kept span, is refused with a clear message
  (the streamer asks the agent to change cuts); so are zooms or pop-ups left outside the kept spans. A start before the
  VOD's 0 or an end past its length is clamped. After a trim, `prune-subs` runs (edits on words no longer shown go).
  Going past the extract's margin (`MARGIN`, 5 s) re-extracts, which is slower but works (`ensure_extract`).
- **One edit per burst**: a burst on both edges is one edit (`{"op":"trim","start":Δ,"end":Δ}`): one render, one undo
  entry, refused as a whole.
- **A span outside the moment** (a passage the streamer added, which the skill allows): trimming it leaves the moment's
  window alone, and a trim never moves the window's other edge.
- **Speakers**: labels are read by time, so a shrinking window keeps them all and going back restores the clip; a
  growing window extends the label that touched the bound.
- **Layout**: a trim keeps the layout. A layout stamped (`layouts/<id>.src.json`) for the old window is stamped for the
  new one, or `factory layouts` would re-detect it and lose any correction; Undo puts the stamp back.
- **Preferences**: manual edits are not checked against the VOD's preference rules (the streamer is choosing on
  purpose), like `waived`.
- **Errors** (validation, render failure, a clip file held open by another program) show on the card in plain words
  (same messages as the factory's, translated), and the files are left as they were before the edit.

## 5. Undo

- Before **every** change to a clip — manual edit, or an agent round that touches it — the factory saves the clip's
  state: its recipe, its `subs/<id>.json` (or its absence), its `layouts/<id>.json` and `<id>.src.json`, its moment entry in
  `moments.json` (`start`, `end`, `speakers`), and which published `.mp4` was current. One entry per change; Undo
  restores the newest entry and pops it.
- A burst of trim clicks that renders once is **one** entry.
- An agent round is one entry per clip it changed: when the app sends the round it snapshots **every** clip (a
  `[note]` can change clips the round does not name), and after the round drops the entries of clips whose files did
  not change.
- **Where replaced videos go during a review session** (decided by the streamer, 2026-11-02): a clip replaced by a
  manual edit **or** an agent round no longer goes to `previous/` right away. Its `.mp4` is kept with its undo entry in
  `<WD>/history/<id>/`, so the streamer's clips folder does not fill with near-identical versions.
- **Restoring needs no render**: Undo moves the entry's `.mp4` back as the current clip (the undone one is discarded,
  there is no redo) and restores the files and `rendered.json`. If the `.mp4` is missing, Undo re-renders from the
  restored files.
- **"Finished"**: for each clip changed during the session, the version that was current **before the session's first
  change** moves to `previous/<NN>_<slug>.v<n>.mp4` (the existing rule, so the clips folder looks as it does today:
  the final clip plus the version from before the review); every in-between version is deleted with
  `<WD>/history/`. Starting another VOD, or the app closing, does the same; opening this VOD again with a leftover
  history (a crash) does it first.
- *(My call: the streamer said "an undo button for the last change"; going back more than one step, and the history
  ending at "Finished", are mine, agreed in principle.)*

## 6. The agent after manual edits

- The skill's review mode (step 8) already says a round is applied from the files alone and each named clip's recipe
  is read before changing anything. Make it explicit: **the files on disk are the truth; earlier turns of the
  conversation may be stale** (manual edits and undos happen between rounds without Claude).
- The app adds one line to the next message (`Clip changes:`, `Changes:` or `keep`) when clips or moments were edited
  by hand or undone since the last round, e.g. `Edited by hand since the last round: 3, 5.`, so the skill re-reads them (and tells `clip-editor` to keep the bounds of a hand-trimmed moment). Wording is the builder's.
- `subtitle-checker` and `clip-editor` must keep manual subtitle fixes and censoring: `subs/<id>.json` marks the
  entries the streamer made (e.g. a `manual` flag per fix, censor and drop, or a separate list), and the agents'
  prompts say never to change or remove them. The renderer ignores the marker. Words the streamer *cleared* by hand
  (uncensored, or a fix put back to Whisper's word) are recorded too, so an agent does not re-apply its own edit.
- Words shown merged (glued elisions, a word with an added word) map to several transcript words: an edit on them is
  stored on the first underlying word, with `drop` for the others. *(Builder's call, recorded.)*
- `factory diff` is unchanged: after a manual edit the next diff is against the last render, which already includes
  it.

## 7. Factory and app plumbing

New `factory` subcommands (machine-read output, English, JSON), called by the Rust side outside any Claude session:

- `factory edit <vod> <id> <edit-json>`: validates and applies one edit (the shapes of section 4), saves the undo entry,
  renders if needed, prints the new clip card (`id`, file, title, description, duration). On error: nothing changed,
  exit ≠ 0, the message on stderr.
- `factory history undo <vod> <id>`: restores the newest history entry (section 5), prints the clip card.
- `factory history snapshot <vod> [--ids <ids>]`: saves an undo entry for each id, every published clip by default (the
  app calls it before sending an agent round); `factory history prune <vod>` drops afterwards the entries of clips the
  round did not change.
- `factory history finish <vod>`: what "Finished" does to the history (section 5); safe to run with no history.
- During a change, `output.publish()` keeps the replaced `.mp4` in the clip's open undo entry instead of `previous/`.
- A JSON form of the clip's rendered words for the Subtitles tab: each word with its start, the text shown, and
  whether it is fixed / censored (by hand or by the agent) / dropped. (A `--json` flag on `factory subs` or a new
  command: builder's call.)
- How many undo steps a clip has (for the button): in the clip card of `factory clips` / `edit` / `undo`.

- `factory trim-moment <vod> <id> [--start Δ] [--end Δ]`: the Trim of the validation screen, on a proposed moment
  (nothing rendered yet). Same rules as the clip Trim (clamped to the VOD, 0.5 s minimum, 180 s maximum, `speakers` and
  the layout stamp as in section 4) but it only rewrites `moments.json`. Makes that moment's preview and still again
  and prints its data (the `factory moments` shape); if they cannot be made, the files go back. No undo: a moment is
  not a published clip. The next round's message names the moment (section 6).

Tauri commands mirroring these (`clip_words`, `edit_clip`, `trim_moment`, `undo_clip`), each refused while an agent round runs. A
manual render is per clip; two clips can be edited one after the other while one renders — whether they render in
parallel or queued is the builder's call (queued is safer for CPU).

The demo backend (`app/src/demo/`) gets the same commands so the screens can be tried with `npm run demo`; a
`demo-render`-style path renders a demo clip for real (`dev/demo/`, no VOD needed).

## 8. Left to the builder

- Exact JSON shapes of the edit commands and of the words list.
- Debounce mechanics, the word box's widgets, colours of the marks.
- Where the "manual" marker lives in `subs/<id>.json` (must stay backward compatible: older files load as "made by the
  agent").
- Parallel or queued manual renders.
- Test split: factory edits/undo in pytest (offline, with fixtures in `tests/`), the card in vitest like
  `review.test.ts`, one `slow` test that renders a trimmed clip.

## 9. Success criterion

On a VOD with rendered clips, the streamer, without sending any message to Claude:
extends one clip's end by 0.5 s, fixes one word, censors one word, adds a missing word — each visible in the new
render; then undoes the censoring and gets the previous clip back; then asks the agent for a change on the same clip,
and the agent's result keeps the fixed and added words; then undoes the agent's change.
