# VOD to Clips — how to use it

## Run

In a WSL or Linux terminal:

```bash
cd ~/vod-to-clips
claude
```

Then in Claude Code:

```text
/clips c:/vods/2026-10-21_14-11-18.mp4 https://www.twitch.tv/videos/XXXXXXXXXX
```

- The Twitch link is optional, but it brings the chat (better detection, chat bubbles in the clips). Twitch VODs expire after a few weeks: run the factory soon after the live.
- If the alignment with Twitch fails, you can give the offset by hand as a 3rd argument (in seconds).
- Add `--lang fr` for a French stream: a new VOD is then transcribed in French and its clips written in French, and Claude and the factory talk to you in French (English by default). A VOD keeps the language it was first prepared in; `--force transcribe` with the other language redoes it.
- The command runs on Sonnet. No need for Opus.

## Requirements

- The Twitch chat and the audio alignment use TwitchDownloaderCLI. Put its path in the `TWITCH_DOWNLOADER` environment variable, for example in `~/.bashrc`:

  ```bash
  export TWITCH_DOWNLOADER="/mnt/c/Path/To/TwitchDownloaderCLI.exe"
  ```

  Without this variable, the VOD is processed without chat (everything else works).

- Under WSL the factory treats the tools as Windows programs (`wslpath`, `explorer.exe`, `c:/...` paths become `/mnt/c/...`). On native Linux it uses Linux tools and paths as they are. The detection can be overridden with `FACTORY_WSL=1` or `FACTORY_WSL=0` (for example under WSL with a Linux TwitchDownloaderCLI and ffmpeg).

## Steps

1. **Preparation** (10 to 30 min the first time): audio, Whisper transcription on the GPU, chat, alignment. Running `/clips` again on the same VOD does not redo this work. In the app, the start screen also takes **instructions for the AI** (free text: the kind of moments to favour, what to focus on) and an optional **part to process** (`from` / `to`, in the video file's time, not the Twitch live time). Only that part is transcribed and searched; a moment you take outside it later (a new moment, a longer trim) gets its missing piece transcribed on the fly. Reopening a VOD with these fields empty keeps the earlier instructions and part.
2. **Validation page** in your browser: a video preview, the image of the vertical render and the proposed hook for each moment. In the app's validation screen (not this browser page), each moment also has the same **Start / End** buttons as the Trim tab of a finished clip (−0.5, −0.1, +0.1, +0.5 s): if a moment should be a little longer or shorter, you see it there and fix it without asking Claude. The preview and the image are made again once you stop clicking.
3. **You answer in Claude**, in plain words: "keep 1, 3 and 5; start 3 ten seconds earlier; on 2 the camera is bottom left".
4. **Finished clips** in `d:/clips/<date>/`:
   - `01_title.mp4`: the clip.

## Fixing a finished clip

After the render, watch the clips and tell Claude what to change, per clip, in plain words: "start 3 seconds earlier", "the subtitle at 0:20 says pin, it's pain", "the zoom at 0:12 should be on my face". Times are the ones you see in the clip you are watching. Only the clips you comment on are redone, and only for what you asked; Claude answers with exactly what changed. In the app, each clip has its own box on the review screen and "Send changes" sends the round. You can repeat as many times as you want. In the terminal, just write the correction after Claude's report.

The new version keeps the usual file name. The old one is kept in a `previous/` folder next to the clips (`previous/01_title.v1.mp4`, then `v2`...), so you can always go back.

When you open a VOD you already worked on, the app asks: review the finished clips, go back to the moment preview, or start over. Starting over moves the old clips to `previous/`.

## Editing by hand

On the review screen, each clip also has tabs for quick fixes that do not need Claude and are rendered right away:

- **Trim**: move the start and the end of the clip by −0.5, −0.1, +0.1 or +0.5 s per click. Clicks in a row add up and the clip is rendered once you stop.
- **Subtitles**: click a word to fix it, censor it (or uncensor it), remove it (or restore a removed word), add a word before or after it, switch it between the streamer's and the media's voice (the highlight colour; not offered with a separate mic track), or reset a word you changed.
- **Text**: change the texts of the clip (hook, title, description).
- **Ask the agent**: the box described above, for anything else.

**Undo** goes back one change at a time, whether you made it by hand or Claude did. During a review the replaced versions are kept aside; when you press "Finished", only the version from before the review is kept in `previous/`.

## Preferences

In the app, the **Preferences** button (top of the window) sets how your clips look and how they are edited, once, without asking Claude every time:

- **Subtitles**: font, size, vertical position, one word at a time or groups of 2–4 words, highlight of the word being said, and the colors of the text, of the highlight and of the content's voice (a cartoon or a video you watch). The preview on the right shows the result.
- **Layout**: face cam at the top or the bottom, and its height (Auto keeps each clip's own). Only for streams with the cam beside the content.
- **Editing**: zooms on big reactions (on/off, strength, how many), cuts in dead time (on/off, and how long a silence must be to be cut), chat pop-ups (only with the VOD's Twitch link), the hook at the start.

They apply to the clips edited from then on: a VOD keeps the preferences it was edited with, review rounds included, and finished clips never change. To give an old VOD the new look, reopen it and go back to the moment preview. If you ask Claude for something your preferences turn off ("add a zoom when I scream" with zooms off), it is done for that clip only.

## Better quality (OBS)

**Separate mic track** (more reliable joke-pause detection, subtitles without the content's voices):

1. Settings → Output → Output Mode: **Advanced**.
2. Recording tab → Audio Track: tick **1** and **2**.
3. Audio Mixer → gear → **Advanced Audio Properties**: mic on tracks **1 and 2**, every other source on track **1** only.
4. Recording format: MKV or fragmented MP4.

**Full-quality webcam** (optional): the free OBS plugin *Source Record*.

## For the curious

- Cache of each VOD: `~/vod-to-clips/work/<VOD name>/`.
- Tests: `uv run pytest -q`.
- Subtitles missing over quiet speech (a cartoon under your voice): `uv run python -m factory retranscribe <vod> <start> <end>` transcribes that passage again, louder (times in VOD seconds); then ask for the clip again.
- Design: `docs/2026-10-21-clip-factory-design.md`.
