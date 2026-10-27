# Open-sourcing VOD to Clips — design

Date: 2026-10-24. Status: draft for approval.

## Intent

VOD to Clips goes public as a real open-source tool that **any French- or English-speaking streamer** can use. The owner is fine with other people using it.

It started as a way to get the Windows installer signed for free (SignPath Foundation), because Smart App Control blocks unsigned installers and apps with no "run anyway" option. The owner chose to **defer signing**: for now the README tells users to turn Smart App Control off. Open-sourcing stands on its own.

Success: a public repo on GitHub, with an unsigned installer published as a GitHub release, that works for a streamer other than the owner, in French or English, once Smart App Control is off.

## Goals

1. Publish without leaking anything private: viewers' data, the owner's personal email, copyrighted stream captures.
2. Make the tool work for any French- or English-speaking streamer (no owner-specific channel, formats or language).
3. Publish an unsigned installer as a GitHub release, with clear instructions for Smart App Control.

## Non-goals

- **Code signing (deferred).** Section 7 keeps what was learned so it can be picked up later.

- Languages other than French and English. The README explains where a developer would add one; the owner won't.
- Paid services of any kind (unchanged constraint).
- Rewriting the history of the existing repo.
- A contributor community process (no CONTRIBUTING guide, issue templates, etc. unless trivial).

## Anti-goals (failure even if it technically works)

- Any real viewer username or chat message, or any real stream capture, reachable in the public repo, including its history.
- The owner's personal email on any commit of the public repo.
- A streamer other than the owner getting clips that assume the owner's channel, watch parties, or French.
- Breaking the owner's current flow (French, their channel) along the way.

## Findings that shaped this (scan of 2026-10-24)

- *(Done since, 2026-10-25)* English is now the project's default language: code, docs, internal protocol strings between app, skill and factory, CLI output and the app's default; French is a setting (`FACTORY_LANG=fr`, `--lang fr`, the app's language menu). See `2026-10-25-english-first-design.md`.

- No secrets (keys, tokens, passwords) in the 131 commits.
- `tests/fixtures/frames/` (41 images): real captures of the owner's streams, showing their face, viewers' usernames and messages in the chat overlay, and copyrighted content (cartoons, web pages).
- `tests/fixtures/chat_sample.json`: ~800 real chat messages with viewer names, plus the VOD and channel ids.
- `tests/fixtures/fr_speech.wav`: a synthetic (robot) voice, owned by no one. Stays public.
- Owner's email on all 131 commits as author; their Windows username in old paths in docs and history. The same email is already visible in other public repos of the owner, so this repo alone is not the whole problem.
- Dependencies (Rust, npm, Python) are all permissive (MIT, Apache-2.0, BSD, MPL-2.0, Zlib, Unicode). The optional `cuda` extra pulls NVIDIA proprietary libraries at install time, not bundled. ffmpeg (GPL build) and TwitchDownloaderCLI (MIT) are downloaded at first launch, not bundled. `uv.exe` (MIT/Apache-2.0) and the YuNet model (MIT) are bundled.
- Owner-specific code: `factory/config.py` `STREAMER_ACCOUNT` (the owner's channel); `clip-selector.md` and `subtitle-checker.md` name the account and its formats; Whisper language hard-coded to `"fr"` (`factory/transcribe.py`); hooks, titles, descriptions, summaries required in French in the agents; French-only censor list (`config.CENSOR_PATTERNS`); the subtitle checker's rules are about French; hard-coded `/mnt/d/...` paths in docs and CLAUDE.md.

## Decisions

### 1. Repositories and history (decided by the owner)

- The current GitHub repo `LezardSC/twitch-clip-factory` stays **private and untouched**, as the archive of the full history and the real fixtures.
- A **new public repo** starts from a **single commit** containing the cleaned tree. No history rewrite; nothing private can leak from an old commit.
- From then on, development happens in the public repo.

### 2. Test fixtures (decided by the owner)

- The 41 real frames move to a **private fixtures repo**, cloned next to the project. The layout tests that need them **skip when it is absent**; everything else runs on GitHub Actions and for contributors. The owner runs the full suite locally.
- `chat_sample.json` is replaced by a **smaller made-up sample**: invented usernames and messages written for the tests, same TwitchDownloader JSON format, covering what the chat, chat-bubble, render and CLI tests need (bots, streamer messages, emotes, laughs, bursts).
- `fr_speech.wav` stays.

### 3. Personal email (owner's task)

The owner makes sure the personal email disappears from GitHub for good: noreply address in the global git config (`117669219+LezardSC@users.noreply.github.com`), "Block command line pushes that expose my email" turned on, and whatever else is needed for the existing public repos. The public repo's first commit must use the noreply address; the plan checks this before the first push.

### 4. Any streamer, French or English (decided by the owner)

- **One language setting.** The app's existing language setting (French/English, `FACTORY_LANG`, `--lang fr|en`) now also means **the language the streamer streams in**: Whisper transcribes in it, and the agents write hooks, titles, descriptions, summaries and excerpts in it. The settings screen shows a note explaining this (in French and English): changing the language changes both the app's text and the language the VODs are transcribed and the clips are written in. This replaces the rule in `app/src-tauri/src/lang.rs`'s header that clip text follows the VOD's spoken language independently of the setting.
- **No channel name in code or prompts.** The streamer's login comes from the downloaded chat file (`streamer.login` in TwitchDownloader's JSON) instead of `STREAMER_ACCOUNT`. Prompts say "the streamer", with no account name.
- **Stream formats.** The moment types (joke pause, big reaction, personal moment, gameplay) are kept and written for any kind of stream; the prompts stop assuming watch parties as the main format.
- **Prompts stay in English** (existing constraint) and take the language as a parameter rather than existing in two copies.
- **Subtitle checker:** the French rules stay; English gets its own rules (Whisper mistakes, slang not to "fix") and its own list of words TikTok penalises. The renderer's automatic censor list (`CENSOR_PATTERNS`) gets an English list too, chosen by the language.
- **Other languages:** not supported. The README lists the places a developer would change to add one.

### 5. License and docs (license is the designer's call)

- **MIT** license (all dependencies are permissive; MIT matches the ecosystem). `LICENSE` at the repo root, copyright "LezardSC".
- **README in French and English** (two files, `README.md` in English linking to `README.fr.md`, or the reverse — builder's call) for streamers and developers: what it does, requirements (Windows, Claude subscription), install, use, uninstall, privacy, build from source, adding a language.
- The existing `app/README.md` content (install for friends, build) is folded into these.
- Owner-specific paths (`/mnt/d/...`, the Windows username) removed from docs and CLAUDE.md.
- `CLAUDE.md`'s constraint on user-facing text: already done by the English-first work ("English by default, French when the language setting is French").

### 6. Smart App Control, privacy, uninstall (decided by the owner, details are the designer's call)

- **Smart App Control:** both READMEs explain, near the install steps, that Windows 11's Smart App Control blocks the installer because it is not signed, and how to turn it off (Windows Security → App & browser control → Smart App Control settings → Off). They say plainly what that means: Windows stops blocking unknown apps in general, and on some Windows versions it cannot be turned back on without reinstalling Windows. Users decide.
- **Privacy:** the READMEs say the app sends VOD transcripts, chat and screenshots to Anthropic through the user's own Claude Code (link to Anthropic's privacy policy), and downloads tools and models from GitHub, Hugging Face and PyPI. Nothing else leaves the PC.
- **Uninstall:** the NSIS uninstaller exists; the READMEs also explain removing the data downloaded at first launch (the app's local data folder) and the clips folder if wanted.

### 7. Code signing — deferred, notes for later

Not part of this work. Kept so it can be picked up without redoing the research:

- SignPath Foundation's conditions (https://signpath.org/terms, read 2026-10-24): OSI license for every component, no proprietary component, already released in the form to be signed, a "Code signing policy" section in the README with "Free code signing provided by SignPath.io, certificate by SignPath Foundation.", team roles, a privacy statement, uninstall instructions, MFA on GitHub and SignPath, automated builds with origin verification, manual approval of every signing request. The publisher shown to users would be "SignPath Foundation".
- Open questions for SignPath: the app requires Claude Code (proprietary, installed separately); the optional GPU path downloads NVIDIA's proprietary CUDA libraries at run time.
- What would need signing: the NSIS installer, `VOD to Clips.exe` and the NSIS-generated uninstaller, the only files unique to this build. Third-party binaries pass Smart App Control as they are: on 2026-10-24, with Smart App Control on, fresh copies of uv 0.13.5, TwitchDownloaderCLI 1.56.5 and ffmpeg 9.0.2 (Gyan) ran, and the venv's Python loaded every native module (cv2, onnxruntime, ctranslate2, faster_whisper, numpy, scipy, av, PIL).

### 8. Release

1. Public repo live, CI green (tests that need private fixtures skipped).
2. Unsigned release built by the existing `installer` workflow, published as a GitHub release with notes describing what the app does and pointing to the Smart App Control instructions.
3. Check: the installer from the release installs and runs on the owner's PC (Smart App Control off), in French and in English.

## Constraints

- No paid services; no Opus in the runtime flow; deps only in the uv venv (unchanged).
- The owner's flow (French, their channel, WSL usage) keeps working throughout.
- Order matters: nothing goes public before the cleaning is done and checked.

## Left to the builder

- Name of the public repo and of the private fixtures repo (default: `vod-to-clips` public, the private `twitch-clip-factory` renamed to `vod-to-clips-archive`, and `vod-to-clips-fixtures`).
- How the tests find the private fixtures (env var, sibling folder, or both) and how they skip.
- The exact made-up chat sample, as long as every test that used the real one still covers the same behavior.
- README file layout and wording.
- The English subtitle rules and English censor list, modeled on the French ones.
- The final check that nothing private remains (a scan of the tree to be published for viewer names and messages from the old sample, the owner's personal email, Windows username, channel and the old VOD/channel ids). "LezardSC" stays allowed where it is the owner's identity: the copyright line, the noreply address, the GitHub repo URL.

## Designer's calls (settled without the owner, check while reading)

- MIT license (see 5).
- The Smart App Control, privacy and uninstall sections of the READMEs (see 6).
- The internal design and plan docs (`docs/*.md`, `docs/superpowers/`) are published, scrubbed of the owner's paths, username and channel name; they are useful history for contributors.
- A test workflow (pytest `-m "not realvod and not slow"`, `npm test`, `cargo test`) is added next to `installer.yml`, since the public repo needs CI on every push.
- Versions are aligned (`package.json`, `Cargo.toml`, `tauri.conf.json`, `pyproject.toml`) before the first release.
- Changing the language does not invalidate an already prepared VOD cache; the note in the settings says the language applies to the next VOD.
