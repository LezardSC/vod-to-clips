# Preferences (0.4.0, step 1) — Design

Date: 2026-11-02
Status: draft, awaiting the streamer's approval (reviewed by a builder check, 2026-11-02)
Parent spec: `docs/2026-10-21-clip-factory-design.md` (update its sections 7–8 when this ships).

## 1. Intent

Version 0.3.0 makes good clips, but every choice about how a clip looks or how it is edited is hard-coded
(`factory/config.py`, `factory/subtitles.py`, `factory/geometry.py`, the rules in `.claude/agents/clip-editor.md`).
A streamer who wants another font, the cam at the bottom or no zooms has to ask an agent every time, for every clip.

0.4.0 gives the streamer the power to set these things **once, themselves**, in a **Preferences** screen of the app.
Every clip made afterwards follows them, without any message to an agent.

This is the first step of 0.4.0. A later, separate project ("personal adjustments") will let the streamer tweak one
clip by hand (move one cut, change one zoom). It is **out of scope here**.

## 2. Goals, non-goals, anti-goals

### Goals

- A Preferences button in the app opens a screen with three tabs — **Subtitles**, **Layout**, **Editing** — and a
  live preview.
- Saved once per user on this computer; applied to every clip made after the change.
- Defaults reproduce exactly today's clips: a streamer who never opens Preferences sees no difference.

### Non-goals

- Per-clip manual adjustments (next project).
- Re-rendering finished clips when preferences change.
- The terminal `/clips` usage from Claude Code: the streamer only uses the app now. The skill still runs under the
  hood, driven by the app; it only needs to receive what the app passes.
- Downloading fonts at runtime.

### Anti-goals

- A setting that the agents can silently ignore (e.g. "zooms off" and a clip with a zoom). Editing settings are
  enforced by the factory's checks, not only by the agent prompt.
- A preference that lets text land under TikTok's UI (buttons on the right, caption at the bottom).
- A fix during the review step that changes a clip's whole look (see §5).
- A visually busy screen: it follows the app's existing plain style.

## 3. The screen

Opened from a **Preferences** button in the app (the builder picks where it lives; the home/setup screen is the
natural place). Same plain style as the rest of the app — the brainstorm mockup's styling is not wanted, only its
contents. All labels in English, French when the app's language is French (`app/src/i18n.ts`).

Buttons: **Reset to defaults**, **Save**.

### Live preview

A 9:16 phone frame with two plain coloured blocks labelled **"Cam"** and **"Content"** (different colours), and a
sample subtitle line animating word by word in the chosen settings. **Not** a frame from a real clip: the streamer
may have moved or deleted their clips. The preview follows the subtitle settings (font, size, position, mode, colours,
highlight) and the layout settings (cam side, cam height). Editing settings have no preview.

The preview must look like the render: the same font files, the same outline, the same placement rule, the same
group splitting. Exact pixel identity with libass is not required; obvious mismatches (wrong position, wrong wrapping)
are bugs.

### Subtitles tab

| Setting | Choices | Default (today) |
|---|---|---|
| Font | a set of bundled free fonts, each shown in its own face | Anton |
| Size | slider | today's size (`SUB_SIZE` 104) |
| Vertical position | slider | today's (`SUB_POS`, line middle at 60 % from the bottom) |
| How words appear | one word at a time / groups of words | groups |
| Words per group (groups only) | 2 / 3 / 4 | 3 (`MAX_WORDS`) |
| Highlight the word being said | on / off | on |
| Text colour | colour choice | white |
| Highlight colour (streamer) | colour choice | `#FFE000` |
| Content's subtitle colour | colour choice | `#7FD4FF` |

- **Content's subtitle colour** is the colour that marks the watched content's voice (cartoon, video), today
  `SUB_HIGHLIGHT_CONTENT`. *Builder's reading, to keep consistent with today:* it is the highlight colour for the
  content's words, as now; if highlighting is off, it colours the content's words entirely so the two voices stay
  distinguishable.
- Colour choice: a small palette of swatches plus a free colour picker is fine; the builder decides.
- The position slider can only reach positions where the whole line stays inside the safe zone (`SAFE_TOP_Y` to
  `SAFE_BOTTOM_Y`, clear of the right-hand buttons) at the chosen size. The hint under it says so.
- The line-length limit (`MAX_CHARS`) must follow the size so a bigger font never overflows the width.
- One word at a time with highlight on: the single word is shown in the highlight colour (that is how the mockup
  behaved and the streamer accepted it).

**Fonts.** Ship them in `factory/fonts/` with their licence files, like Anton. Proposed set (from the mockup):
Anton, Bebas Neue, Montserrat (Black), Poppins (ExtraBold), Bangers, Luckiest Guy. Requirements, which may change the
list: free licence allowing redistribution (OFL or Apache 2.0 — check each), and **full French glyph coverage**
(é è ê à â ç ù û ô î ï œ « » ’) — drop or replace any font missing one. Fonts are used for subtitles only; the hook
keeps Anton *(my call)*.

### Layout tab

| Setting | Choices | Default |
|---|---|---|
| Face cam | top / bottom | top |
| Face cam height | **Auto** (default) or a slider value | Auto = today's height, computed per clip from the cam's aspect (`cam_out_h`) |

Hint: *"Only for streams with a cam beside the content. Full-cam and no-cam clips aren't affected."* (scenes
`facecam` and `content_only` ignore both settings.)

- Bottom puts the camera band at the bottom of the output and the content above it (`geometry.compose`, render
  filter graph, and `render.py` placement of the hook and chat pop-ups, which today assume the band is at the top:
  `comp.cam_out_h` used as the top bound).
- Cam height *(my call)*: stored as `auto` (default, today's per-clip computed height) or a fixed share of the
  output height that then applies to every cam_content clip; the preview draws ~34 % for Auto. The cam crop keeps its aspect ratio, so a different height means cropping the cam region around the
  face (`face_in_cam`) rather than stretching it. Range is the builder's call, roughly 25–45 % of the height.
- The subtitles are not moved automatically when the cam side changes; the streamer sees the overlap in the preview
  and sets the position.

### Editing tab

| Setting | Choices | Default |
|---|---|---|
| Zooms on big reactions | on / off | on |
| Zoom strength | normal / tight | normal = today's framing |
| How many zooms | few / normal / lots | normal (today: 1–3 per clip) |
| Cuts in dead time | on / off | on |
| What counts as dead time | slider, seconds | 3 s (today's "never cut a pause shorter than ~3 s") |
| Chat pop-ups | on / off | on |
| Hook at the start | on / off | on |

Explanations shown on the screen (wording the builder may polish, both languages):
- Dead time: *"A silence or hesitation longer than this can be cut out of the clip. Shorter pauses are always kept."*
- Chat pop-ups: *"Only works when you give the VOD's Twitch link: that's where the chat comes from."*

Meaning:
- **Zooms off** → no zooms in any recipe. **How many** → the clip-editor's target count (few ≈ 0–1, normal ≈ 1–3,
  lots ≈ 3–5; still only on real reactions). **Strength** → render-side tightness of the zoom crop
  (`geometry.FACECAM_ZOOM_FACE_HEIGHTS` for `facecam`; for `cam_content`, how tight the 9:16 slice is around the
  face); normal = current values. *(My call: no "light" option — today's `cam_content` zoom is already the widest
  9:16 slice the cam box allows, so a lighter one would pull in content and overlays.)*
- **Cuts off** → exactly one span. **Dead time** → the minimum pause the clip-editor may cut. Cuts-off clips can still
  be at most 90 s: the editor trims start/end instead.
- **Chat pop-ups off** → no popups. **Hook off** → no hook shown on the video; the post title and description are
  still written.

## 4. How settings reach the clips

Two kinds of settings:

- **Look settings** (font, size, position, mode, words per group, highlight, colours, cam side, cam height, zoom
  strength) are read by the factory at render time (`subtitles.write_ass`, `geometry`, `render`) instead of the
  `config.py` constants, which become the defaults.
- **Editing settings** (zooms on/how many, cuts on/dead time, pop-ups on, hook on) are rules for `clip-editor`: the
  skill passes them in the dispatch, the agent follows them, and `factory check recipe` **rejects** a recipe that
  breaks them (zoom when zooms are off, more than one span when cuts are off, a popup when pop-ups are off, a hook
  when the hook is off — the `Recipe` schema needs an empty/absent hook allowed), unless the clip carries a waiver for that rule (§5). This mirrors how `content_only`
  already rejects zooms. The dead-time and zoom-count settings are guidance only (not checkable reliably).

Storage:
- The app saves the preferences in its config directory (`app_config_dir`, next to the saved language, see
  `app/src-tauri/src/commands.rs` / `lang.rs`), as one JSON file. One schema, validated in `factory/schemas.py`;
  unknown/missing fields fall back to defaults so older files keep working.
- How the factory and the skill get them (env var with the file path, a CLI argument, a copy in the work dir) is the
  builder's call, as long as §5 holds.

## 5. When preferences apply (decided)

**Preferences are fixed per VOD when its clips are edited.**

- When a VOD's validated moments go to editing (step 6 of the skill: extract → `clip-editor` → render), the app writes
  a copy of the current preferences into the work dir (e.g. `<WD>/preferences.json`), the same way the VOD's language
  is recorded. Every later step for that VOD — render, render retries, **review-round fixes (step 9)** — uses that copy, never the current preferences.
- Changing Preferences never touches finished clips.
- To get the new look on an old VOD, the streamer uses the existing "back to the moment preview" (re-edits the kept
  moments from scratch): that is a new edit, so it takes a new copy of the current preferences. "Start over" likewise.
- Work dirs from before 0.4.0 have no copy: they render with the defaults (= today's look).
- **An explicit request wins, for that clip only** *(decided by the streamer)*. When the streamer asks for something
  the snapshot turns off — "add a zoom at 0:12" with zooms off, adding a scene from elsewhere (a cut) with cuts off, a
  pop-up or a hook when those are off — at the moment preview (step 5 adjustments) or in a review round (step 9),
  it is done for that clip. The clip records the waived rule (e.g. a per-clip override list next to its recipe, or
  in it; the builder picks the form), `check recipe` accepts the recipe under that waiver, and later rounds on the
  same clip keep it. Other clips of the VOD still follow the snapshot. The waiver is only ever set from a streamer's
  request, never on the agent's own initiative.

## 6. Constraints

- No paid services; fonts bundled, OFL/Apache only, licence files shipped; nothing downloaded at runtime.
- Same behaviour on Windows and Linux/WSL (fonts already bundled per OS-independent path).
- Spec and agent prompt changes in English; UI text English/French via the existing i18n.
- No Opus in the runtime flow (unchanged).
- Never commit real viewer names, chat messages or stream captures (tests use synthetic data).

## 7. Left to the builder

- Where the Preferences button sits, exact control types (swatches vs picker, slider ranges and steps).
- Whether the preview is canvas or DOM, and how close it gets to libass.
- The transport of preferences from the app to factory and skill (§4), the snapshot's exact file name and the moment
  it is written, as long as §5 holds.
- The final font list (§3 requirements).
- Zoom-strength value for tight; cam-height range.
- `demo-render` (test environment) should be able to take a preferences file, so every look setting can be checked
  without Claude or a VOD.
- Tests: defaults render byte-identical ASS to today's; each check-recipe rule; cam-bottom composition and hook/popup
  placement; snapshot used on review fixes; old work dir without a snapshot.
