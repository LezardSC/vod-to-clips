<p align="center"><img src="assets/logo-256.png" alt="VOD to Clips logo" width="180"></p>

# VOD to Clips

*[Version française](README.fr.md)*

Turn a Twitch VOD into vertical TikTok / Instagram Reels clips. You pick a VOD, Claude proposes the moments worth clipping, you keep the ones you like, and the app edits them: vertical 1080×1920 framing, subtitles, a hook, zooms on your reactions, chat pop-ups. You get clips ready to post.

It is a Windows and Linux (Ubuntu/Debian) app that drives [Claude Code](https://claude.com/claude-code) with your own Claude subscription. Everything else (transcription, video work) runs on your PC.

> Works for streams in **English or French**. The app itself speaks both.

## How it works

1. **Pick your VOD**, the video file OBS recorded, and optionally paste its Twitch link. The link brings in the chat, which helps find the moments and lets clips show chat messages. You can also give the AI a first instruction ("mostly the funny moments", "focus on the Elden Ring part") and process only part of the VOD ("from 3:00:00 to the end"): only that part is transcribed, which saves time.

   ![Pick your VOD](docs/screenshots/pick-vod.png)

2. **The app works through the VOD**: it extracts the audio, transcribes it with Whisper (on your NVIDIA GPU if you have one), downloads the chat and lines it up with the video, then Claude reads the whole timeline and looks for moments: joke pauses, big reactions, personal stories, gameplay highlights. Only moments that clear the bar are proposed, sometimes none.

   ![Working on the VOD](docs/screenshots/progress.png)

3. **Validate the moments.** For each one you get a video preview, a picture of the vertical framing, the proposed hook and a short summary. Tick the ones to keep, and ask for changes in plain words: "start 3 ten seconds earlier", "on 2 the camera is bottom left".

4. **Get your clips** in `Videos/clips/<date>/`:
   - `01_title.mp4`: the clip.

Clips are 90 seconds at most, with context before the reaction so they make sense on their own.

## Requirements

- **Windows 10 or 11**, 64-bit, with **Smart App Control turned off** for now (see [below](#windows-blocks-the-installer)),
  or **Ubuntu 24.04+ / Debian 13+**, 64-bit, with a desktop. Other Linux distributions aren't supported yet: [open an issue](https://github.com/LezardSC/vod-to-clips/issues) if you'd like yours.
- **A Claude subscription**, Pro ($20/month) at least. A long VOD uses a lot of messages: the app shows your Claude usage at the top so you can keep an eye on it.
- An **NVIDIA GPU** is recommended: transcription is much faster on it. Without one it runs on the CPU.
- An internet connection on first launch, and a few GB of disk space for the tools and models.

You don't need to install Python, ffmpeg or anything else yourself.

## Install

> [!IMPORTANT]
> **For now you must turn off Windows' Smart App Control before installing, or Windows will block the installer.** The app isn't code-signed yet. See [Windows blocks the installer](#windows-blocks-the-installer) below for how, and what it means.

1. Download `VOD to Clips_x.y.z_x64-setup.exe` from the [latest release](https://github.com/LezardSC/vod-to-clips/releases/latest).
2. Run it. No administrator rights are needed: the app installs for your account only.
3. On first launch the app downloads its tools (ffmpeg, Python and its libraries, TwitchDownloader, the transcription model). Allow a few minutes.

   ![First launch](docs/screenshots/setup.png)

4. If Claude Code isn't installed, the app tells you how to install it, then asks you to log in with your Claude account.

### Linux

1. Download `VOD to Clips_x.y.z_amd64.deb` from the [latest release](https://github.com/LezardSC/vod-to-clips/releases/latest).
2. Install it from the folder you downloaded it to: `sudo apt install ./VOD*_amd64.deb`. This also installs ffmpeg and the video codecs the app needs from your distribution. If you installed it with `dpkg -i` instead and it stopped on missing dependencies, run `sudo apt install -f` to finish.
3. Start *VOD to Clips* from your applications menu, or run `vod-to-clips` in a terminal. The first launch downloads the rest of the tools, as on Windows.

#### In WSL

The `.deb` also runs in WSL 2 on Windows 11 (Ubuntu 24.04+), through WSLg, which is handy for testing. On Windows, use the Windows version for normal use. Under WSL the app sets itself up:

- It uses the graphics card through WSL's Direct3D driver.
- **Videos in the app play without sound.** WSLg's sound server (the part of WSL that passes Linux audio to Windows) locks up after a few seconds of playback: Windows stops taking its audio and everything waiting on it gets stuck. With sound on, the app's videos would stop and then the whole window would freeze. This is a WSLg bug with no reliable workaround (restarting WSL only helps for a few seconds), so the app turns preview sound off under WSL. Your clips themselves keep their sound.

### Windows blocks the installer

The installer isn't code-signed yet. On Windows 11, **Smart App Control** blocks unsigned apps with no "run anyway" button. To install VOD to Clips you have to turn it off: *Windows Security → App & browser control → Smart App Control settings → Off*.

Be aware of what that means: Windows stops blocking unknown apps in general, not just this one, and on some Windows versions Smart App Control can't be turned back on without reinstalling Windows. It's your call.

If you only see the blue SmartScreen window ("Windows protected your PC"), click *More info → Run anyway*.

## Language

The app is in English, or in French if your system is in French. You can switch between VODs with the menu at the top right.

The setting is also **the language you stream in**: a new VOD is transcribed in it, and its clips (subtitles, hooks, titles, descriptions) are written in it. A VOD you already prepared keeps the language it was prepared in, so switch before starting a new VOD.

## Tips for better clips

**Record your mic on its own audio track** in OBS. The app then tells your voice apart from the content's, which makes joke pauses easier to detect and keeps the content's voices out of the subtitles:

1. *Settings → Output → Output Mode*: **Advanced**.
2. *Recording* tab → *Audio Track*: tick **1** and **2**.
3. *Audio Mixer* → gear → *Advanced Audio Properties*: mic on tracks **1 and 2**, every other source on track **1** only.
4. Recording format: MKV or fragmented MP4.

**Run it soon after your stream.** Twitch deletes VODs after a few weeks, and the chat goes with them.

## Privacy

VOD to Clips sends your VOD's transcript, chat messages and screenshots of the video to Anthropic, through your own Claude Code session, so Claude can choose and edit the moments ([Anthropic's privacy policy](https://www.anthropic.com/legal/privacy)). On first launch it downloads its tools and models from GitHub, PyPI and Hugging Face. Nothing else leaves your PC: the video itself is processed locally.

## Uninstall

Uninstall *VOD to Clips* from *Settings → Apps*. To also remove what the app downloaded on first launch, delete `%LOCALAPPDATA%\com.clipfactory.app`. Your clips stay in `Videos\clips` until you delete them.

On Linux: `sudo apt remove vod-to-clips`, then delete `~/.local/share/com.clipfactory.app` for the downloaded tools. Your clips stay in `~/Videos/clips`.

## For developers

The app is three layers:

- **`app/`**: the desktop app ([Tauri](https://tauri.app): Rust in `app/src-tauri/`, TypeScript screens in `app/src/`). It installs the tools, runs Claude Code and shows the screens.
- **`.claude/`**: the `/clips` Claude Code skill that runs the whole flow, and the agents that make judgment calls (picking moments, checking the framing, writing the edit, proofreading subtitles). They run on Sonnet.
- **`factory/`**: a Python package that does all the mechanical work: audio, Whisper transcription, chat alignment, layout detection, previews, rendering. Agents write JSON that `factory/schemas.py` validates; the factory applies it. Agents never touch video directly.

The design is in [`docs/2026-10-21-clip-factory-design.md`](docs/2026-10-21-clip-factory-design.md) and [`docs/2026-10-23-gui-app-design.md`](docs/2026-10-23-gui-app-design.md).

The app icons and logos are made from `assets/logo.png`: see [`assets/README.md`](assets/README.md) to regenerate them.

### Run from source

You need [uv](https://docs.astral.sh/uv/), Node.js, Rust and ffmpeg.

```bash
uv sync                 # add --extra cuda with an NVIDIA GPU
cd app && npm install
```

Without the app, you can run the flow straight from Claude Code in the repo: see [`docs/USAGE.md`](docs/USAGE.md). Add `--lang fr` for a French stream (English is the default).

```text
/clips d:/vods/2026-10-21_14-11-18.mp4 https://www.twitch.tv/videos/XXXXXXXXXX --lang fr
```

Outside the app, clips go to `~/Videos/clips` on Windows and `~/clips` on Linux and WSL; set `FACTORY_CLIPS` to choose another folder.

### Test without a VOD or Claude

Freeze one prepared VOD into a snapshot once, then replay it as often as you like:

```bash
uv run python -m factory demo-snapshot <vod>
cd app && npm run demo                          # the app on a scripted backend, with a bar to jump between screens
uv run python -m factory demo-render --open     # re-render the snapshot's clips into dev/demo/out/
```

### Tests

```bash
uv run pytest -q -m "not realvod"   # Python; "slow" tests load Whisper or render video
cd app && npm test                  # TypeScript screens
cd app/src-tauri && cargo test      # Rust side
```

The layout-detection tests need real stream captures, which are kept out of this repo (they show viewers' names). Without them those tests are skipped; everything else runs, and GitHub Actions runs it on every push.

### Build the installer

Push a `v*` tag, or run the `installer` workflow by hand from the Actions tab: it builds the NSIS installer on a Windows runner and the `.deb` on an Ubuntu 24.04 runner (fetching uv and the face model itself), and a tag also publishes both in one GitHub release. Use it if Smart App Control is on on your PC: it blocks cargo's build scripts (`os error 4551`).

To build locally: put a recent `uv.exe` in `app/src-tauri/resources/`, check that `models/` holds the face detection model (`face_detection_yunet_2023mar.onnx`), then run `npm install` and `npm run bundle` in `app/`. The installer lands in `app/src-tauri/target/release/bundle/nsis/`. On Linux, put the `uv` binary in `app/src-tauri/resources/` instead, install Tauri's [Linux build dependencies](https://tauri.app/start/prerequisites/#linux) and run `npm run bundle:linux`: the `.deb` lands in `bundle/deb/`. The bundle configs are only used by these scripts: `tauri.bundle.conf.json` adds `factory/`, `models/`, `.claude/`, `pyproject.toml`, `uv.lock` and `.python-version` as resources, `tauri.bundle.windows.conf.json` / `tauri.bundle.linux.conf.json` add uv and the installer format. So `cargo test` and `tauri dev` don't need uv.

### Adding a language

Only English and French are supported. To add one, change:

- `factory/lang.py` (`tr`, the factory's messages) and `factory/config.py` (`CENSOR_PATTERNS`, the words always censored in subtitles);
- `.claude/agents/subtitle-checker.md` (proofreading and censoring rules for that language) and the `--lang` handling in `.claude/skills/clips/SKILL.md`;
- `app/src/i18n.ts` (the screens) and `app/src-tauri/src/lang.rs` (the language setting and the Rust side's messages);
- the moment-type labels in `factory/page.py`.

## License

[MIT](LICENSE).

Logo © Hordake (https://www.instagram.com/horzeau_/), used with permission. All rights reserved: the logo is not covered by the MIT license, so a fork must use another one. See [`assets/README.md`](assets/README.md).
