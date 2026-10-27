# Test Environment Implementation Plan

> **Historical record.** Since 2026-10-25 the project is English-first: English is the default language, French is a setting, and the internal protocol strings quoted here changed (`garde` → `keep`, `Changements :` → `Changes:`, `Rendu terminé:` / `Rendu échoué:` → `Render done:` / `Render failed:`, `Dossier de travail :` → `Work dir:`). French strings below are the values at the time. See `docs/superpowers/specs/2026-10-25-english-first-design.md`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Test the app's screens and the final clip rendering at zero Claude tokens: a demo snapshot of one real run, an app demo mode that replays it, and a re-render command that works from it.

**Architecture:** A Python module `factory/demo.py` copies a real work cache into `dev/demo/` (a `DemoWorkDir`: a work dir with a fixed folder, no real VOD, output in `dev/demo/out/`). It adds a generated showcase recipe and writes `demo.json` (the validation payload, with relative paths). Two new CLI commands use it: `demo-snapshot` and `demo-render`. In the app, `api.ts` switches at build time (`VITE_DEMO`) to a scripted backend (`app/src/demo/backend.ts`). That backend emits the same events as the Rust side, from `demo.json`, under a scenario picked from a dev bar.

**Tech Stack:** Python 3 + pydantic + ffmpeg (uv venv), pytest; TypeScript + Vite + Tauri 2, vitest + happy-dom.

**Spec:** `docs/superpowers/specs/2026-10-25-test-environment-design.md`

## Global Constraints

- No paid services, no Claude calls, no network in either mode.
- Python deps only in the uv venv; no new npm runtime dependency.
- User-facing text in French, dev bar labels and error messages included. Spec and code comments in English.
- `dev/` is gitignored. Real `work/` and clips folders (`config.CLIPS_ROOT`) are never written by the demo commands or the demo mode.
- The installed app (`npm run bundle` / `npm run build`) contains no demo code. `npm run dev`, `tauri dev` and `npm run bundle` behave as before.
- Existing tests keep passing: `uv run pytest -q -m "not realvod"`, `npm test` (in `app/`), `cargo test` (in `app/src-tauri/`).
- Branch `feat/test-environment`, PR into `0.1.3` (never `main`).

## Review Focus

1. `demo-snapshot` pointed at a destination inside the real work root (or at the source cache itself) must refuse, not wipe a real cache. The test is in Task 2.
2. `demo-render` on a recipe whose spans go past the extract must fail with a French message, without trying to read a VOD that isn't there. The test is in Task 3.
3. Demo mode started before any snapshot exists (`dev/demo/demo.json` missing) must show a French banner that says how to make one, not a blank screen or a JS error. The test is in Task 4.
4. A production build must not contain the demo backend. The grep check is in Task 5.
5. A source cache whose moments have no chat message in any recipe-less moment can't produce a showcase recipe. The snapshot must say so in French and still produce the rest. The test is in Task 2.

---

## File Structure

- Modify `factory/paths.py`: split `WorkDir.__init__` so the folder binding is reusable. Add `DemoWorkDir`.
- Modify `factory/render.py`: pull `extract_covers` out of `_ensure_extract`.
- Create `factory/demo.py`: `DEMO_DIR`, `DemoError`, `showcase_recipe`, `snapshot`, `render_demo`, `write_demo_json`.
- Modify `factory/cli.py`: the `demo-snapshot` and `demo-render` subcommands.
- Create `tests/test_demo.py`.
- Modify `.gitignore`: add `dev/`.
- Create `app/src/demo/backend.ts`: the scripted backend and scenarios. Create `app/src/demo/backend.test.ts`.
- Create `app/src/demo/bar.ts`: the dev bar.
- Modify `app/src/api.ts`: pick the real or the demo implementation.
- Modify `app/src/main.ts`: mount the dev bar in demo mode.
- Create `app/src/vite-env.d.ts`, `app/.env.demo`, `app/src-tauri/tauri.demo.conf.json`. Modify `app/vite.config.ts`, `app/package.json`, `app/tsconfig.json` if needed.
- Modify `CLAUDE.md`: one line on the test environment.

---

### Task 1: `DemoWorkDir` and `extract_covers`

**Files:**
- Modify: `factory/paths.py` (class `WorkDir`)
- Modify: `factory/render.py:159-168` (`_ensure_extract`)
- Test: `tests/test_demo.py`

**Interfaces:**
- Produces:
  - `class DemoWorkDir(WorkDir)`, with `__init__(self, root: Path, vod: Path | None = None)`:
    - `self.dir = root`, which is created if missing. No `_claim_dir`, no `source.json` fingerprint;
    - `self.vod = vod or root / "source.mp4"`. That path doesn't need to exist;
    - `output_dir` property → `root / "out"`;
    - every other attribute (`moments`, `chat`, `recipe(i)`…) is the same as in `WorkDir`.
  - `WorkDir._bind(self, d: Path) -> None`: the attribute and subfolder setup that today follows `_claim_dir` in `__init__`. Both classes call it.
  - `extract_covers(wd: WorkDir, moment_id: int, spans: list[Span]) -> bool` in `factory/render.py`. It returns True when `extracts/<id>.json` exists and covers `spans` with `MARGIN`, the same test as today. `_ensure_extract` uses it.

- [ ] **Step 1: Write the failing tests**

```python
def test_demo_workdir_uses_its_folder_and_never_the_clips_root(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CLIPS_ROOT", tmp_path / "clips")
    wd = DemoWorkDir(tmp_path / "demo")
    assert wd.dir == tmp_path / "demo"
    assert wd.output_dir == tmp_path / "demo" / "out"
    assert wd.recipe(2) == tmp_path / "demo" / "recipes" / "2.json"
    assert not (tmp_path / "demo" / "source.json").exists()
    assert not (tmp_path / "clips").exists()

def test_demo_workdir_keeps_a_given_vod(tmp_path, mono_track_vod):
    assert DemoWorkDir(tmp_path / "demo", vod=mono_track_vod).vod == mono_track_vod

def test_extract_covers(tmp_path):
    wd = DemoWorkDir(tmp_path / "demo")
    spans = [Span(start=10, end=20)]
    assert not extract_covers(wd, 1, spans)
    (wd.extracts_dir / "1.json").write_text(json.dumps({"extract_start": 9.0, "end": 20.0}))
    assert extract_covers(wd, 1, spans)
    assert not extract_covers(wd, 1, [Span(start=10, end=40)])
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_demo.py -q`
Expected: FAIL (ImportError: `DemoWorkDir`, `extract_covers`).

- [ ] **Step 3: Implement `WorkDir._bind`, `DemoWorkDir` and `extract_covers`**

`test_ensure_extract_reuses_covering_extract_and_redoes_short_one` in `tests/test_render.py` must keep passing unchanged.

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_demo.py tests/test_render.py tests/test_paths.py -q -m "not slow"`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add factory/paths.py factory/render.py tests/test_demo.py
git commit -m "feat(factory): a work dir rooted in a fixed folder, for the demo snapshot"
```

---

### Task 2: `demo-snapshot`

**Files:**
- Create: `factory/demo.py`
- Modify: `factory/cli.py` (parser, `COMMANDS`)
- Modify: `.gitignore` (add `dev/`)
- Test: `tests/test_demo.py`

**Interfaces:**
- Consumes: `DemoWorkDir`, `render._ensure_extract`, `page._collect(wd, progress) -> (offset, items)` (file fields are `Path`s), `chat.load_messages`, `schemas.Recipe/Layout/Box`.
- Produces:
  - `DEMO_DIR: Path = config.PROJECT / "dev" / "demo"`.
  - `class DemoError(Exception)`. Its message is in French, through `tr()`.
  - `COPIED: tuple[str, ...] = ("moments.json", "chat.json", "chat_raw.json", "transcript.json", "state.json", "info.json", "layouts", "recipes", "subs", "extracts")`. These are the files and folders copied when they exist. Nothing else is copied: no `audio_*.wav`, `twitch_audio.m4a`, `timeline/`, `source.json`.
  - `showcase_recipe(moment: Moment, messages: list[ChatMessage], layout: Layout | None) -> Recipe | None`:
    - spans `[moment.start, min(moment.end, moment.start + 30)]`;
    - popups: the first 2 messages whose `t` is inside the span, `at = msg.t`, default duration;
    - one content zoom from 40 % to 50 % of the span. Its focus is `layout.content`, or `Box(x=480, y=270, w=960, h=540)` when there's no layout or no content box;
    - `hook` and `post_title` = `moment.hook`, `post_description = "Recette de démonstration (pop-ups + zoom contenu)."`;
    - None when no message falls inside the span.
  - `snapshot(src: WorkDir, dest: Path = DEMO_DIR, progress=None) -> tuple[Path, str | None]`. Steps:
    1. Refuse with `DemoError` if `dest` resolves inside `config.WORK_ROOT` or equals `src.dir`.
    2. Empty `dest` (`shutil.rmtree`) and copy `COPIED`.
    3. Showcase: take the first moment, in `moments.json` order, that has no recipe in `src` and for which `showcase_recipe` returns a Recipe. Write that recipe to `dest`. Then run `_ensure_extract(DemoWorkDir(dest, vod=src.vod), id, recipe.spans)`, which extracts from the real VOD.
    4. Build the validation assets with `page._collect(DemoWorkDir(dest, vod=src.vod), progress)`, so they land under `dest/out/_validation/`.
    5. `write_demo_json(dest, offset, items, clips=[])`.
    6. Return `(dest, warning)`. `warning` is the French sentence `tr("aucun moment sans recette n'a de message de chat : pas de recette vitrine", "no moment without a recipe has a chat message: no showcase recipe")` when step 3 found nothing, otherwise None.
  - `write_demo_json(dest: Path, offset: float | None, items: list[dict], clips: list[str]) -> Path`. It writes `dest/demo.json` = `{"offset": offset, "moments": [...], "clips": clips}`. Each moment has the `MomentAssets` keys, and `preview`/`still`/`debug` are paths relative to `dest`, POSIX-style (`out/_validation/previews/1.mp4`), or null.
- CLI: `factory demo-snapshot <vod> [--dest DIR]`. It runs through the normal `main` path: the VOD must exist, `wd` = its cache. On success it prints `tr(f"Snapshot de démo : {dest}", f"Demo snapshot: {dest}")`, plus the warning on stderr if there is one, and returns 0. On `DemoError` it prints to stderr and returns 2.

- [ ] **Step 1: Write the failing tests**

Add a `src_wd` fixture to `tests/test_demo.py`, in the style of the `wd` fixture in `tests/test_render.py`:
- `mono_track_vod`, `CLIPS_ROOT` and `WORK_ROOT` monkeypatched under `tmp_path`;
- moments `moment_dict(1, 1.0, 8.0)` and `moment_dict(2, 10.0, 18.0)`;
- `LAYOUT` for both ids;
- `chat_raw.json` from `FIXTURES/chat_sample.json`, and `chat.json` with one message at `t=12.0` (same shape as `test_render.py`);
- a transcript, `state.json`, `info.json` (via `probe` or hand-written duration 20);
- `recipe_dict(spans=[{"start": 1.0, "end": 8.0}])` for moment 1, plus `extract(vod, 1.0, 8.0, wd.extract(1))`;
- dummy `audio_mix.wav` and `timeline/chunk_01.md`.

```python
def test_showcase_recipe_uses_chat_and_a_content_zoom():
    r = showcase_recipe(Moment(**moment_dict(2, 10.0, 18.0)), [msg("a", 12.0), msg("b", 13.0), msg("c", 14.0), msg("z", 30.0)], LAYOUT)
    assert [p.comment_id for p in r.popups] == ["a", "b"]
    assert [(z.target, z.focus) for z in r.zooms] == [("content", LAYOUT.content)]
    assert r.spans[0].start == 10.0 and r.spans[0].end == 18.0

def test_showcase_recipe_none_without_chat():
    assert showcase_recipe(Moment(**moment_dict(2, 10.0, 18.0)), [msg("z", 30.0)], None) is None

def test_snapshot_copies_what_render_needs_and_nothing_heavy(src_wd, tmp_path):
    dest, warning = snapshot(src_wd, tmp_path / "demo")
    assert warning is None
    for name in ("moments.json", "chat.json", "chat_raw.json", "transcript.json", "state.json", "info.json",
                 "layouts/1.json", "recipes/1.json", "extracts/1.mp4"):
        assert (dest / name).exists(), name
    assert not (dest / "audio_mix.wav").exists() and not (dest / "timeline").exists()

def test_snapshot_writes_a_showcase_recipe_and_its_extract(src_wd, tmp_path):
    dest, _ = snapshot(src_wd, tmp_path / "demo")
    r = load_json(Recipe, dest / "recipes" / "2.json")
    assert r.popups and r.zooms[0].target == "content"
    assert (dest / "extracts" / "2.mp4").exists()
    assert not src_wd.recipe(2).exists()  # the source cache is untouched

def test_snapshot_demo_json_has_relative_existing_paths(src_wd, tmp_path):
    dest, _ = snapshot(src_wd, tmp_path / "demo")
    data = json.loads((dest / "demo.json").read_text(encoding="utf-8"))
    assert [m["id"] for m in data["moments"]] == [1, 2] and data["clips"] == []
    for m in data["moments"]:
        assert not Path(m["preview"]).is_absolute() and (dest / m["preview"]).exists()
    assert not (tmp_path / "clips").exists()  # config.CLIPS_ROOT, monkeypatched

def test_snapshot_refuses_a_destination_inside_the_work_root(src_wd):
    with pytest.raises(DemoError):
        snapshot(src_wd, config.WORK_ROOT / "demo")
    with pytest.raises(DemoError):
        snapshot(src_wd, src_wd.dir)
    assert src_wd.moments.exists()

def test_snapshot_without_chat_warns_and_still_works(src_wd, tmp_path):
    src_wd.chat.write_text("[]")
    dest, warning = snapshot(src_wd, tmp_path / "demo")
    assert warning and "vitrine" in warning
    assert (dest / "demo.json").exists() and not (dest / "recipes" / "2.json").exists()

def test_cli_demo_snapshot(src_wd, tmp_path, capsys):
    assert main(["demo-snapshot", str(src_wd.vod), "--dest", str(tmp_path / "demo")], work_root=config.WORK_ROOT) == 0
    assert "Snapshot de démo" in capsys.readouterr().out
```

The `src_wd` fixture must build its `WorkDir` with `root=config.WORK_ROOT` (the monkeypatched one), so `main(..., work_root=...)` finds the same cache. `msg(id, t)` is a small helper that builds a `ChatMessage` with the `test_render.py` fields.

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_demo.py -q`
Expected: FAIL (ImportError: `factory.demo`).

- [ ] **Step 3: Implement `factory/demo.py` and the `demo-snapshot` subcommand. Add `dev/` to `.gitignore`.**

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_demo.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add factory/demo.py factory/cli.py tests/test_demo.py .gitignore
git commit -m "feat(factory): demo-snapshot freezes one run's cache for the test environment"
```

---

### Task 3: `demo-render`

**Files:**
- Modify: `factory/demo.py`, `factory/cli.py`
- Test: `tests/test_demo.py`

**Interfaces:**
- Consumes: `DemoWorkDir`, `extract_covers`, `render.render_clip`, `write_demo_json`, `paths.open_path`.
- Produces:
  - `render_demo(root: Path = DEMO_DIR, ids: list[int] | None = None) -> list[Path]`:
    - `ids` None means every moment that has a recipe;
    - `wd = DemoWorkDir(root)`;
    - for each id: if `not extract_covers(wd, id, recipe.spans)`, raise `DemoError(tr(f"clip {id} : la recette sort de l'extrait du snapshot (pas de VOD en mode démo) ; refaire demo-snapshot ou raccourcir les spans", f"clip {id}: the recipe goes past the snapshot's extract (no VOD in demo mode); redo demo-snapshot or shorten the spans"))` before calling `render_clip`;
    - afterwards, rewrite `demo.json`'s `clips` with the rendered files relative to `root`, keeping its other keys.
  - Missing `root/demo.json` → `DemoError` with the hint `uv run python -m factory demo-snapshot <vod>`.
- CLI: `factory demo-render [--ids 1,2] [--open] [--dir DIR]`.
  - It takes no VOD. `main` dispatches it **before** the VOD lookup (a `_NO_VOD_COMMANDS = {"demo-render": ...}` check right after parsing).
  - It prints `clip {i} : {path}` per clip, as `render` does.
  - `--open` calls `open_path` on each clip.
  - Exit codes: 2 on `DemoError`, `SchemaError` or `RenderError`; 1 on `FfmpegError`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.slow
def test_demo_render_writes_into_the_snapshot_only(src_wd, tmp_path):
    dest, _ = snapshot(src_wd, tmp_path / "demo")
    out = render_demo(dest, [1, 2])
    assert [p.parent for p in out] == [dest / "out", dest / "out"] and all(p.exists() for p in out)
    data = json.loads((dest / "demo.json").read_text(encoding="utf-8"))
    assert data["clips"] == [p.relative_to(dest).as_posix() for p in out]
    assert not (tmp_path / "clips").exists()

def test_demo_render_refuses_a_recipe_past_the_extract(src_wd, tmp_path, monkeypatch):
    dest, _ = snapshot(src_wd, tmp_path / "demo")
    r = json.loads((dest / "recipes" / "1.json").read_text(encoding="utf-8"))
    r["spans"] = [{"start": 1.0, "end": 19.0}]
    (dest / "recipes" / "1.json").write_text(json.dumps(r))
    monkeypatch.setattr("factory.demo.render_clip", lambda *a: pytest.fail("must not render"))
    with pytest.raises(DemoError, match="extrait"):
        render_demo(dest, [1])

def test_cli_demo_render_without_snapshot(tmp_path, capsys):
    assert main(["demo-render", "--dir", str(tmp_path / "nothing")]) == 2
    assert "demo-snapshot" in capsys.readouterr().err
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_demo.py -q`
Expected: FAIL (`render_demo` not defined).

- [ ] **Step 3: Implement `render_demo` and the `demo-render` subcommand**

- [ ] **Step 4: Run the tests, slow ones included**

Run: `uv run pytest tests/test_demo.py -q`
Expected: PASS.

- [ ] **Step 5: Try it on the real cache**

Run:
```
uv run python -m factory demo-snapshot "C:/vods/2026-10-22_21-01-35_extrait20.mp4"
uv run python -m factory demo-render
```
Expected:
- `dev/demo/` exists, with `demo.json` listing 4 moments;
- `recipes/2.json` (or the first recipe-less moment that has chat) holds popups;
- `dev/demo/out/` contains 2 MP4s;
- nothing new in the real clips folder.

If the VOD isn't at that path, ask the user where it is. Don't skip this step.

- [ ] **Step 6: Commit**

```bash
git add factory/demo.py factory/cli.py tests/test_demo.py
git commit -m "feat(factory): demo-render re-renders the snapshot's clips without Claude or VOD"
```

---

### Task 4: Scripted demo backend

**Files:**
- Create: `app/src/demo/backend.ts`
- Test: `app/src/demo/backend.test.ts`

**Interfaces:**
- Consumes: the types of `app/src/api.ts` (`Phase`, `Failure`, `ClaudeStatus`, `Quota`, `Done`, and the `Moment` type of `screens/validate.ts`).
- Produces:

```ts
export type Scenario =
  | "setup" | "setup-error" | "claude-missing" | "login"
  | "vod" | "progress" | "validate" | "done" | "done-error"
  | "failed-login" | "failed-quota" | "failed-claude" | "failed-factory";
export const SCENARIOS: Record<Scenario, string>; // French dev bar labels, e.g. "Installation", "Erreur d'installation", "Claude absent", "Connexion", "VOD", "Progression", "Validation", "Fini", "Fini (échec)", "Échec : connexion", "Échec : quota", "Échec : Claude", "Échec : factory"
export type DemoData = { offset: number | null; moments: Moment[]; clips: string[] }; // paths relative to root
export type DemoApi = typeof realApi;               // same keys and signatures as `api` in api.ts
export type DemoOn = typeof realOn;
export function joinPath(root: string, rel: string): string; // uses the separator found in `root`
export function createDemo(opts: {
  scenario: Scenario;
  root: string;                         // absolute path of dev/demo
  load: () => Promise<DemoData>;        // rejects when demo.json is missing
  stepMs: number;                       // pause between scripted events; 0 in tests
}): { api: DemoApi; on: DemoOn };
```

Behavior. Event names and payloads are exactly those listened to in `main.ts` and `setup.ts`: `phase` `{phase, busy}`, `step`, `say`, `progress`, `quota`, `moments` `{moments}`, `done`, `setup_progress` `{step, fraction}`.

- **`runSetup`:**
  - `setup`: emits `setup_progress` for steps `"tools"` 0.3 and `"models"` 0.6, then never resolves. The install screen stays.
  - `setup-error`: rejects once with `"Le téléchargement des outils a échoué.\ncurl: (6) Could not resolve host"`, then resolves on the retry.
  - Every other scenario: emits a step at fraction 1 and resolves.
- **`claudeStatus`:**
  - `claude-missing`: `Missing` on the first call, then Ready.
  - `login`: `NotLoggedIn` on the first call, then Ready.
  - Otherwise: `{kind: "Ready", auth_method: "claude.ai", subscription: "pro"}`.
  - The first Ready emits `quota` `{five_hour: 0.32, seven_day: 0.11}`.
  - For scenarios after the VOD screen, it also schedules the autoplay with `setTimeout(stepMs)`.
- **`openClaudeLogin`, `openOutput`, `setLang`:** resolve and do nothing. `getLang` returns the last `setLang` value, or null.
- **Job script** (`startJob` or autoplay):
  1. `phase` Preparing busy;
  2. `progress` "Transcription de l'audio…";
  3. `phase` Selecting busy;
  4. `step` "Select";
  5. `say` "Je lis la timeline et je cherche les meilleurs moments.";
  6. `step` "Layouts";
  7. `moments` with the paths joined to `root`;
  8. `phase` Validating not busy.

  How each scenario plays it:
  - `progress`: stops after step 5.
  - `failed-*`: after step 1, emits `phase` `{kind: "Failed", data: {reason, message, detail}}`. `reason` is Login / Quota / Claude / Factory. `message` is a French sentence, `detail` a short raw text, null for Login.
  - `validate`: the full script.
  - `done` and `done-error`: the full script, then `confirmSelection([firstId])`.
  - If `load()` rejects, the script emits `phase` Failed with reason Factory and the message `"Snapshot de démo absent : lancez « uv run python -m factory demo-snapshot <vod> » d'abord."`, and `startJob` resolves.
- **`sendMessage(text)`:**
  - in Validating: `phase` Validating busy → `say` "D'accord, j'ai ajusté les moments." → `moments` → `phase` Validating not busy;
  - otherwise: `say` that same sentence, then the current phase, not busy.
- **`confirmSelection(ids)`:**
  1. `phase` Editing busy;
  2. `step` "Edit";
  3. `say` "Je monte les clips.";
  4. `step` "Subtitles";
  5. `phase` Rendering busy;
  6. `progress` "clip 1 : rendu…";
  7. `done`. In `done-error`: `{ok: false, message: "Le rendu du clip 1 a échoué.", files: []}`. Otherwise: `{ok: true, message: `${n} clip(s) prêt(s)`, files: clips.length ? clips joined to root : ids.map(i => `clip ${i}`)}`.
- **`cancelJob`:** `phase` Idle not busy.
- **`on(event, handler)`:** returns `Promise<() => void>`. The returned function unsubscribes.

- [ ] **Step 1: Write the failing tests**

Use a `run(scenario, data?)` helper that builds `createDemo({scenario, root: "C:\\demo", load, stepMs: 0})`, subscribes to every event name above, and records `[name, payload]` pairs.

```ts
it("validate_autoplays_to_validation_with_rooted_paths", async () => {
  // runSetup, then claudeStatus → Ready, then wait for the autoplay
  expect(phases(events)).toEqual(["Preparing", "Selecting", "Validating"]);
  expect(momentsPayload(events)[0].preview).toBe("C:\\demo\\out\\_validation\\previews\\1.mp4");
  expect(names(events)).toContain("quota");
});
it("progress_stops_while_selecting", /* last phase Selecting, busy true; no moments event */);
it("failed_quota_reports_a_quota_failure", /* last phase {kind:"Failed", data:{reason:"Quota"}} */);
it("missing_snapshot_fails_with_the_snapshot_hint", /* load rejects → Failed, reason Factory, message contains "demo-snapshot" */);
it("setup_error_rejects_once_then_resolves", /* first runSetup rejects with a 2-line string, the second resolves */);
it("setup_never_finishes", /* runSetup still pending after flushing timers; setup_progress fractions [0.3, 0.6] */);
it("login_is_not_logged_in_then_ready", /* claudeStatus kinds: NotLoggedIn then Ready */);
it("claude_missing_then_ready", /* Missing then Ready */);
it("chat_in_validation_refreshes_moments", /* sendMessage → Validating busy, say, moments, Validating not busy */);
it("confirm_renders_then_done_lists_clips", /* data.clips ["out/01_a.mp4"] → done.files ["C:\\demo\\out\\01_a.mp4"], ok true */);
it("done_error_ends_with_a_failed_done", /* done.ok false */);
it("cancel_goes_idle");
it("join_path_uses_the_root_separator", () => {
  expect(joinPath("C:\\demo", "out/a.mp4")).toBe("C:\\demo\\out\\a.mp4");
  expect(joinPath("/home/x/demo", "out/a.mp4")).toBe("/home/x/demo/out/a.mp4");
});
```

Use `vi.useFakeTimers()` and `await vi.runAllTimersAsync()` to flush the scripted pauses, except in `setup_never_finishes`, where you check the promise is still pending.

- [ ] **Step 2: Run them to verify they fail**

Run (in `app/`): `npx vitest run src/demo/backend.test.ts`
Expected: FAIL (cannot resolve `./backend`).

- [ ] **Step 3: Implement `app/src/demo/backend.ts`**

Use one small event bus (a `Map<string, Set<handler>>`) and an async `play(steps)` helper that awaits `stepMs` between emits. `backend.ts` must only import *types* from `../api` (`import type`), so there is no import cycle at runtime.

- [ ] **Step 4: Run the tests**

Run (in `app/`): `npm test`
Expected: PASS (all suites).

- [ ] **Step 5: Commit**

```bash
git add app/src/demo/backend.ts app/src/demo/backend.test.ts
git commit -m "feat(app): scripted demo backend replaying a snapshot under a scenario"
```

---

### Task 5: Demo mode wiring and the dev bar

**Files:**
- Modify: `app/src/api.ts`, `app/src/main.ts`, `app/vite.config.ts`, `app/package.json`, `app/tsconfig.json` (only if `vite/client` types are needed)
- Create: `app/src/demo/bar.ts`, `app/src/vite-env.d.ts`, `app/.env.demo`, `app/src-tauri/tauri.demo.conf.json`
- Modify: `CLAUDE.md`
- Test: `app/src/demo/bar.test.ts`

**Interfaces:**
- Consumes: `createDemo`, `SCENARIOS`, `Scenario`, `DemoData` (Task 4). Snapshot layout `dev/demo/demo.json` (Task 2).
- Produces:
  - `api.ts`:
    - the current object and `on` are renamed `realApi` / `realOn`, and keep their exports for the types;
    - `export const DEMO = import.meta.env.VITE_DEMO === "1"`;
    - `export const { api, on } = DEMO ? createDemo({...}) : { api: realApi, on: realOn }`. In demo mode it's built with:
      - `scenario` from `demoScenario()`;
      - `root: __DEMO_ROOT__`;
      - `load: () => fetch(convertFileSrc(joinPath(__DEMO_ROOT__, "demo.json"))).then(r => r.ok ? r.json() : Promise.reject(r.status))`;
      - `stepMs: 400`.
  - `demoScenario(search = location.search): Scenario` in `bar.ts`:
    - the `demo` URL parameter if it's a known scenario;
    - else `import.meta.env.VITE_DEMO_SCREEN` if known;
    - else `"vod"`.
  - `mountBar(host: HTMLElement, current: Scenario): void` in `bar.ts`:
    - a `<nav class="demo-bar">` with one button per `SCENARIOS` entry, labelled in French, plus a "DÉMO" tag;
    - the current scenario's button is disabled;
    - a click sets `location.search = "?demo=" + scenario`. The page reloads and the app starts again under that scenario.
  - `vite.config.ts`: `define: { __DEMO_ROOT__: JSON.stringify(fileURLToPath(new URL("../dev/demo", import.meta.url))) }`. `vite-env.d.ts` declares `__DEMO_ROOT__: string` and references `vite/client`.
  - `.env.demo`: `VITE_DEMO=1`.
  - `tauri.demo.conf.json`, merged over `tauri.conf.json`: `build.beforeDevCommand` = `"npm run dev -- --mode demo"`, and `app.security.assetProtocol.scope` = `["$VIDEO/**", "$APPLOCALDATA/**", "**"]`. The `**` is dev-only; the bundle never reads this file.
  - `package.json` script: `"demo": "tauri dev --config src-tauri/tauri.demo.conf.json"`.
  - `main.ts`: in `DOMContentLoaded`, `if (DEMO) void import("./demo/bar").then((m) => m.mountBar(document.body, m.demoScenario()))`, before the setup runs. A little CSS in `styles.css` for `.demo-bar`, at the top, visibly not part of the app (e.g. a dashed border).
  - `CLAUDE.md` gets one bullet:

    > Test environment (no Claude, no VOD): `uv run python -m factory demo-snapshot <vod>` once, then `npm run demo` in `app/` (screens, dev bar) and `uv run python -m factory demo-render [--ids N] [--open]` (re-render clips into `dev/demo/out/`).

- [ ] **Step 1: Write the failing tests**

```ts
// @vitest-environment happy-dom
it("demo_scenario_reads_the_url_then_falls_back_to_vod", () => {
  expect(demoScenario("?demo=validate")).toBe("validate");
  expect(demoScenario("?demo=nope")).toBe("vod");
  expect(demoScenario("")).toBe("vod");
});
it("bar_has_one_button_per_scenario_and_disables_the_current_one", () => {
  const host = document.createElement("div");
  mountBar(host, "login");
  const buttons = [...host.querySelectorAll("button")];
  expect(buttons.map((b) => b.textContent)).toEqual(Object.values(SCENARIOS));
  expect(buttons.find((b) => b.textContent === SCENARIOS.login)!.disabled).toBe(true);
});
```

- [ ] **Step 2: Run them to verify they fail**

Run (in `app/`): `npx vitest run src/demo/bar.test.ts`
Expected: FAIL (cannot resolve `./bar`).

- [ ] **Step 3: Implement the wiring, `bar.ts`, the config files and the `CLAUDE.md` line**

- [ ] **Step 4: Run every app test and the type check**

Run (in `app/`): `npm test` then `npx tsc --noEmit`
Expected: PASS, no type errors.

- [ ] **Step 5: Check that the production build carries no demo code**

Run (in `app/`): `npm run build`, then `grep -rl "demo-snapshot\|demo-bar" dist`
Expected: the build succeeds and grep prints nothing.

- [ ] **Step 6: Check it in the real app**

Run (in `app/`): `npm run demo`, with the snapshot from Task 3 in place. Check by clicking:
- each dev bar button reaches its screen;
- the validation screen shows the 4 preview videos and stills;
- "valider" goes through editing to the done screen;
- a chat message refreshes the moments;
- the error scenarios show the banner.

Then rename `dev/demo/demo.json` temporarily, open "Validation", and check that the French "Snapshot de démo absent…" banner appears. Restore the file.

Also run `cargo test` in `app/src-tauri/` and `uv run pytest -q -m "not realvod"` at the root, to confirm nothing else broke.

- [ ] **Step 7: Commit**

```bash
git add app/src/api.ts app/src/main.ts app/src/styles.css app/src/demo/bar.ts app/src/demo/bar.test.ts app/src/vite-env.d.ts app/.env.demo app/src-tauri/tauri.demo.conf.json app/vite.config.ts app/package.json CLAUDE.md
git commit -m "feat(app): npm run demo opens the app on the snapshot, with a dev bar to jump between screens"
```

---

## Notes for the executor

- The canned Claude messages live in `backend.ts`, not in `demo.json`. They're hand-written and versioned with the code. The spec had them in `demo.json`; keeping them in code is simpler, and nothing else reads them.
- End every commit message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- When done, open the PR with `--base 0.1.3`. `gh` only works through WSL: `wsl.exe -e bash -lc 'gh ...'`.
