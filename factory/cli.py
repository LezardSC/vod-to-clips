"""Command-line entry point: python -m factory <command>."""

import argparse
import json
import sys
from pathlib import Path

from . import coverage, demo, media, page, prefs, prepare
from .checks import outside_vod_problems, recipe_problems
from .extract import extract
from .geometry import clip_to_vod, parse_clip_time
from .lang import tr
from .media import FfmpegError, frame_sheets
from .paths import WorkDir, local_path, open_path, write_atomic
from .prepare import STEPS
from . import history, output
from .edits import EditError, apply_edit, trim_moment
from .output import OutputError
from .render import RenderError, render_clip
from .schemas import ClipEditRequest, Layout, MomentList, Recipe, SchemaError, SubtitleEdits, TrimEdit, load_json
from .subtitles import apply_edits, clip_segments, clip_words, speakers_for, subtitle_cues
from .transcribe import merge_window, retranscribe_window
from .transcript import load as load_transcript


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="factory")
    sub = p.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("prepare", help="audio, transcript, chat, alignment, hints, timeline")
    pr.add_argument("vod")
    pr.add_argument("--twitch")
    pr.add_argument("--offset", type=float)
    pr.add_argument("--force", action="append", default=[])
    pr.add_argument("--from", dest="start", type=float, help="process from this second of the file (default: start)")
    pr.add_argument("--to", dest="end", type=float, help="process up to this second of the file (default: end)")
    pr.add_argument("--instructions", help="the streamer's instructions for the agents (use --instructions=TEXT)")

    s = sub.add_parser("duration", help="print the VOD's duration in seconds (no cache)")
    s.add_argument("vod")

    s = sub.add_parser("cover", help="transcribe the part of [start, end] (VOD seconds) not transcribed yet")
    s.add_argument("vod")
    s.add_argument("start", type=float)
    s.add_argument("end", type=float)

    s = sub.add_parser("layouts", help="detect the screen layout (webcam, content) of each proposed moment")
    s.add_argument("vod")
    s.add_argument("--force", action="append", default=[])

    s = sub.add_parser("page", help="build the validation page of the proposed moments and open it")
    s.add_argument("vod")
    s.add_argument("--no-open", action="store_true")

    s = sub.add_parser("moments", help="print the validation data (moments, previews, stills) as JSON")
    s.add_argument("vod")

    s = sub.add_parser("check", help="validate an agent's JSON output")
    s.add_argument("kind", choices=["moments", "recipe", "layout", "subs"])
    s.add_argument("vod")
    s.add_argument("id", nargs="?", type=int)

    s = sub.add_parser("retranscribe", help="transcribe one passage again, louder (quiet cartoon speech)")
    s.add_argument("vod")
    s.add_argument("start", type=float)
    s.add_argument("end", type=float)
    s.add_argument("--gain", type=float, default=6.0)

    s = sub.add_parser("subs", help="list the words a clip will show as subtitles (start:word)")
    s.add_argument("vod")
    s.add_argument("id", type=int)
    s.add_argument("--json", action="store_true", help="the cues with their edit state, as JSON (read by the app)")

    s = sub.add_parser("words", help="the transcript's sentences over a period, word by word (start:word)")
    s.add_argument("vod")
    s.add_argument("start", type=float)
    s.add_argument("end", type=float)

    s = sub.add_parser("cliptime", help="turn times on a rendered clip (after cuts) into VOD seconds")
    s.add_argument("vod")
    s.add_argument("id", type=int)
    s.add_argument("times", nargs="+")

    s = sub.add_parser("frames", help="contact sheets of the VOD over a period, to see what is on screen")
    s.add_argument("vod")
    s.add_argument("start", type=float)
    s.add_argument("end", type=float)
    s.add_argument("--every", type=float, default=3.0)

    s = sub.add_parser("demo-snapshot", help="freeze this VOD's cache into dev/demo/ for the test environment")
    s.add_argument("vod")
    s.add_argument("--dest", type=local_path, default=None)

    s = sub.add_parser("demo-render", help="re-render the demo snapshot's clips into dev/demo/out/ (no VOD needed)")
    s.add_argument("--ids")
    s.add_argument("--open", action="store_true")
    s.add_argument("--dir", type=local_path, default=None)
    s.add_argument("--prefs", type=local_path, default=None, help="preferences JSON to render with")

    s = sub.add_parser("clips", help="print the published clips of the VOD as JSON")
    s.add_argument("vod")

    s = sub.add_parser("retire", help="move published clips to previous/")
    s.add_argument("vod")
    s.add_argument("--except", dest="keep", default="")

    s = sub.add_parser("retitle", help="apply a changed title/description to a published clip")
    s.add_argument("vod")
    s.add_argument("id", type=int)

    s = sub.add_parser("edit", help="apply one manual edit (JSON) to a published clip and re-render it")
    s.add_argument("vod")
    s.add_argument("id", type=int)
    s.add_argument("edit", help='a ClipEdit object, e.g. {"op":"trim","edge":"end","delta":0.5}')

    s = sub.add_parser("trim-moment", help="move the start or end of a proposed moment (validation); prints its new data as JSON")
    s.add_argument("vod")
    s.add_argument("id", type=int)
    s.add_argument("--start", type=float, default=0.0, help="seconds the start moves; positive = later")
    s.add_argument("--end", type=float, default=0.0, help="seconds the end moves; positive = later")

    s = sub.add_parser("history", help="the undo history of the published clips")
    s.add_argument("action", choices=["snapshot", "prune", "undo", "finish"])
    s.add_argument("vod")
    s.add_argument("id", nargs="?", type=int)
    s.add_argument("--ids", default="")

    s = sub.add_parser("diff", help="what changed in a clip's recipe and subtitle edits since its last render")
    s.add_argument("vod")
    s.add_argument("id", type=int)

    s = sub.add_parser("prefs", help="print the preferences this VOD's clips are edited with (JSON)")
    s.add_argument("vod")

    s = sub.add_parser("prune-subs", help="remove subtitle edits on words the clip no longer shows")
    s.add_argument("vod")
    s.add_argument("id", type=int)

    for name, what in (("extract", "cut the validated moments out of the VOD"),
                       ("render", "render the validated clips and publish them to the clips folder")):
        s = sub.add_parser(name, help=what)
        s.add_argument("vod")
        s.add_argument("--ids", required=True)
    return p


def _cmd_prepare(args, wd: WorkDir) -> int:
    span = None if args.start is None and args.end is None else (args.start, args.end)
    try:
        s = prepare.run(wd.vod, wd, args.twitch, args.offset, args.force, span=span, instructions=args.instructions)
    except prepare.RangeError as e:
        print(str(e), file=sys.stderr)
        return 2
    print(prepare.summary(s))
    # Machine-read by the skill and the GUI (stdout contract): never translated.
    print(f"Clip language: {wd.language()}")
    print(f"Work dir: {wd.dir}")
    return 0


def _subs_problems(wd: WorkDir, moment_id: int, edits) -> list[str]:
    """Edits must point at words the clip actually shows (they break when the recipe's spans change)."""
    ml = _load_moments(wd)
    moment = next((m for m in ml.moments if m.id == moment_id), None) if ml else None
    if moment is None:
        return [f"subtitles {moment_id}: unknown moment"]
    recipe = load_json(Recipe, wd.recipe(moment_id))
    language = wd.language()  # an unsupported one is not a subtitle problem: fails on its own
    try:
        apply_edits(clip_words(wd, recipe.spans), edits, language=language)
    except ValueError as e:
        return [tr(f"sous-titres {moment_id} : {e} parmi les mots affichés (relancer `factory subs`)",
                   f"subtitles {moment_id}: {e} among the displayed words (re-run `factory subs`)")]
    return []


def _load_moments(wd: WorkDir):
    ml = load_json(MomentList, wd.moments)
    problems = outside_vod_problems(wd, "moments", [(m.start, m.end) for m in ml.moments])
    for p in problems:
        print(p, file=sys.stderr)
    return None if problems else ml


def _cmd_layouts(args, wd: WorkDir) -> int:
    from . import layout

    ml = _load_moments(wd)
    if ml is None:
        return 2
    for m in ml.moments:
        out = wd.layout(m.id)
        src = wd.layout_src(m.id)
        window = {"start": m.start, "end": m.end}
        # Ids are reused across runs: an existing layout is kept only if it was computed for this window.
        same = not src.exists() or json.loads(src.read_text()) == window
        if out.exists() and same and "layouts" not in args.force:
            continue
        frames = layout.sample_frames(wd.vod, m.start, m.end)
        if not frames:
            print(tr(f"moment {m.id} : aucune image lisible entre {m.start:.1f} et {m.end:.1f} s",
                     f"moment {m.id}: no readable frame between {m.start:.1f} and {m.end:.1f} s"), file=sys.stderr)
            return 2
        lay = layout.detect(frames, m.id)
        out.write_text(lay.model_dump_json(indent=2))
        src.write_text(json.dumps(window))
        layout.debug_still(frames[len(frames) // 2], lay, wd.layout_debug(m.id))
        print(f"moment {m.id}: {lay.scene} (confidence {lay.confidence:.2f})")
    return 0


def _cmd_page(args, wd: WorkDir) -> int:
    if _load_moments(wd) is None:
        return 2
    out = page.build(wd)
    print(tr(f"Page de validation : {out}", f"Validation page: {out}"))
    if not args.no_open:
        page.open_in_browser(out)
    return 0


def _preview_progress(i: int, total: int) -> None:
    print(tr(f"Aperçu du moment {i}/{total}…", f"Previewing moment {i}/{total}…"), file=sys.stderr, flush=True)


def _cmd_moments(args, wd: WorkDir) -> int:
    if _load_moments(wd) is None:
        return 2
    print(json.dumps(page.build_assets(wd, _preview_progress), ensure_ascii=False))
    return 0


def _parse_ids(text: str, option: str) -> list[int] | None:
    """A comma-separated list of moment numbers; prints a sentence and returns None when an entry is not one."""
    raw = [x.strip() for x in (text or "").split(",") if x.strip()]
    bad = [x for x in raw if not x.isdigit()]
    if bad:
        print(tr(f"{option} : « {bad[0]} » n'est pas un numéro de moment (attendu : des nombres séparés par des virgules, "
                 f"ex. 1,3)", f"{option}: \"{bad[0]}\" is not a moment number (expected comma-separated numbers, e.g. 1,3)"),
              file=sys.stderr)
        return None
    return [int(x) for x in raw]


def _selected_ids(args, ml) -> list[int] | None:
    """The --ids list, checked against the validated moments; prints a sentence and returns None if not."""
    ids = _parse_ids(args.ids, "--ids")
    if ids is None:
        return None
    known = sorted(m.id for m in ml.moments)
    unknown = [i for i in ids if i not in known]
    if unknown:
        print(tr(f"moment {unknown[0]} inconnu (moments de moments.json : {', '.join(map(str, known))})",
                 f"unknown moment {unknown[0]} (moments in moments.json: {', '.join(map(str, known))})"), file=sys.stderr)
        return None
    return ids


def _cmd_extract(args, wd: WorkDir) -> int:
    ml = _load_moments(wd)
    if ml is None:
        return 2
    ids = _selected_ids(args, ml)
    if ids is None:
        return 2
    by_id = {m.id: m for m in ml.moments}
    prefs.snapshot(wd)  # editing starts: this VOD's clips follow the preferences set now
    for i in ids:
        m = by_id[i]
        out = wd.extract(i)
        extract(wd.vod, m.start, m.end, out)
        print(tr(f"moment {i} extrait : {out}", f"moment {i} extracted: {out}"))
    return 0


def _cmd_render(args, wd: WorkDir) -> int:
    ml = _load_moments(wd)
    ids = _selected_ids(args, ml) if ml else None
    if ids is None:
        return 2
    failed = 0
    for i in ids:
        try:  # render_clip validates the recipe and the subtitle edits itself
            print(f"clip {i}: {render_clip(wd, i)}")
        except (SchemaError, RenderError, OutputError) as e:
            print(str(e), file=sys.stderr)
            failed += 1
    return 2 if failed else 0


def _clip_card(wd: WorkDir, i: int, snapshot: dict | None) -> tuple[str, str, str, float]:
    """Title, description, hook and duration of a published clip: from the snapshot of what was rendered when there
    is one, else from the recipe on disk; a recipe that does not validate gives an empty card instead of an error."""
    if snapshot is not None:
        try:
            r = Recipe.model_validate(snapshot)
            return r.post_title, r.post_description, r.hook, round(r.total(), 1)
        except ValueError:
            pass
    if wd.recipe(i).exists():
        try:
            r = load_json(Recipe, wd.recipe(i))
            return r.post_title, r.post_description, r.hook, round(r.total(), 1)
        except SchemaError:
            pass
    return "", "", "", 0.0


def _card(wd: WorkDir, i: int, clip) -> dict:
    """The clip card the app reads: one published clip, with how many changes of it can be undone."""
    title, description, hook, duration = _clip_card(wd, i, clip.recipe)
    return {"id": i, "file": clip.mp4, "title": title, "description": description, "hook": hook,
            "duration": duration, "undo": history.steps(wd, i)}


def _print_card(wd: WorkDir, i: int) -> None:
    print(json.dumps(_card(wd, i, output.load_rendered(wd).clips[i]), ensure_ascii=False))


def _cmd_clips(args, wd: WorkDir) -> int:
    # Machine-read by the app: JSON, never translated. Never fails on a bad file: the app needs the list to reopen.
    moments = 0
    if wd.moments.exists():
        try:
            moments = len(load_json(MomentList, wd.moments).moments)
        except SchemaError:  # count the entries anyway when the file is JSON
            try:
                raw = json.loads(wd.moments.read_text(encoding="utf-8")).get("moments")
                moments = len(raw) if isinstance(raw, list) else 0
            except (OSError, ValueError, AttributeError):
                moments = 0
    clips = []
    for i, c in sorted(output.load_rendered(wd).clips.items()):
        clips.append(_card(wd, i, c))
    print(json.dumps({"moments": moments, "clips": clips}, ensure_ascii=False))
    return 0


def _cmd_retire(args, wd: WorkDir) -> int:
    keep = _parse_ids(args.keep, "--except")
    if keep is None:
        return 2
    try:
        for i in sorted(output.load_rendered(wd).clips):
            if i in keep:
                continue
            moved = output.retire(wd, i)
            if moved:
                print(f"retired {i}: {moved[0]}")
    except OutputError as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


def _cmd_retitle(args, wd: WorkDir) -> int:
    try:
        print(f"clip {args.id}: {output.retitle(wd, args.id)}")
    except OutputError as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


def _message(e: BaseException) -> str:
    return str(e) or type(e).__name__


def _cmd_edit(args, wd: WorkDir) -> int:
    """One manual edit of a published clip. Any failure before the new clip is published puts every file back."""
    try:
        edit = ClipEditRequest.model_validate({"edit": json.loads(args.edit)}).edit
    except ValueError as e:  # bad JSON or an edit that does not validate: nothing was touched
        print(tr(f"modification invalide : {e}", f"invalid edit: {e}"), file=sys.stderr)
        return 2
    i = args.id
    if i not in output.load_rendered(wd).clips:
        print(tr(f"clip {i} : aucun clip publié", f"clip {i}: no published clip"), file=sys.stderr)
        return 2
    try:
        history.snapshot(wd, i, "manual")
    except (history.HistoryError, OutputError) as e:
        print(str(e), file=sys.stderr)
        return 2
    try:
        nxt = apply_edit(wd, i, edit)
        if nxt == "render" and edit.op == "trim":  # a longer clip may reach a part the streamer did not process
            spans = load_json(Recipe, wd.recipe(i)).spans
            coverage.cover(wd, spans[0].start, spans[-1].end)
        if nxt == "render":
            render_clip(wd, i)
        elif nxt == "retitle":
            output.retitle(wd, i)
    except Exception as e:  # any failure, a locked file included: nothing was published, the files and the clip go back
        message = _message(e)
        try:
            history.rollback(wd, i)
        except Exception as r:  # the edit's own failure stays the main message
            message += "\n" + tr(f"la restauration a aussi échoué : {_message(r)}", f"restoring also failed: {_message(r)}")
        print(message, file=sys.stderr)
        return 2
    if nxt == "none":  # nothing changed: no undo step for it
        history.rollback(wd, i)
    else:
        history.close(wd, i)
    _print_card(wd, i)
    return 0


def _cmd_trim_moment(args, wd: WorkDir) -> int:
    """Validation-screen trim: only moments.json changes; the moment's preview and still are made again. Any failure
    puts the files back, so the moment stays what the screen shows."""
    if _load_moments(wd) is None:
        return 2
    saved = {p: p.read_text(encoding="utf-8") if p.exists() else None for p in (wd.moments, wd.layout_src(args.id))}
    try:
        trim_moment(wd, args.id, TrimEdit(op="trim", start=args.start, end=args.end))
    except (EditError, SchemaError) as e:  # refused: nothing was written
        print(str(e), file=sys.stderr)
        return 2
    try:
        trimmed = next(m for m in load_json(MomentList, wd.moments).moments if m.id == args.id)
        coverage.cover(wd, trimmed.start, trimmed.end)  # a longer moment may reach a part not transcribed yet
        moment = page.build_assets(wd, only=args.id)["moments"][0]
    except Exception as e:  # the media could not be made, a locked file included
        for path, text in saved.items():
            if text is not None:
                write_atomic(path, text)
        print(_message(e), file=sys.stderr)
        return 2
    print(json.dumps(moment, ensure_ascii=False))
    return 0


def _cmd_history(args, wd: WorkDir) -> int:
    try:
        if args.action == "snapshot":
            ids = _parse_ids(args.ids, "--ids") if args.ids else sorted(output.load_rendered(wd).clips)
            if ids is None:
                return 2
            failed = False
            for i in sorted(ids):  # one clip that cannot be saved must not leave the others without undo
                try:
                    history.snapshot(wd, i, "agent")
                except Exception as e:
                    print(_message(e), file=sys.stderr)
                    failed = True
            if failed:
                return 2
        elif args.action == "prune":
            kept = history.prune(wd)
            if kept:
                print("kept: " + ",".join(str(i) for i in kept))
        elif args.action == "undo":
            if args.id is None:
                print(tr("history undo : numéro de clip manquant", "history undo: clip number missing"), file=sys.stderr)
                return 2
            history.undo(wd, args.id)
            _print_card(wd, args.id)
        else:
            for path in history.finish(wd):
                print(f"kept: {path}")
    except Exception as e:  # undo's re-render can fail too: a plain message for the card, never a traceback
        print(_message(e), file=sys.stderr)
        return 2
    return 0


def _cmd_diff(args, wd: WorkDir) -> int:
    from .revision import recipe_changes, subs_changes

    clip = output.load_rendered(wd).clips.get(args.id)
    if clip is None:
        print(tr(f"clip {args.id} : aucun clip publié", f"clip {args.id}: no published clip"), file=sys.stderr)
        return 2
    if clip.recipe is None:
        print("no snapshot: rendered before 0.2.1")
        return 0
    new_recipe = load_json(Recipe, wd.recipe(args.id)).model_dump()
    new_subs = json.loads(wd.subs(args.id).read_text(encoding="utf-8")) if wd.subs(args.id).exists() else None
    lines = recipe_changes(clip.recipe, new_recipe) + subs_changes(clip.subs, new_subs)
    print("\n".join(lines) if lines else "no change")
    return 0


def _cmd_prune_subs(args, wd: WorkDir) -> int:
    from .revision import prune_subs

    for line in prune_subs(wd, args.id):
        print(line)
    return 0


def _cmd_subs(args, wd: WorkDir) -> int:
    ml = _load_moments(wd)
    if ml is None:
        return 2
    moment = next((m for m in ml.moments if m.id == args.id), None)
    if moment is None:
        print(tr(f"moment {args.id} inconnu", f"unknown moment {args.id}"), file=sys.stderr)
        return 2
    recipe = load_json(Recipe, wd.recipe(args.id))
    if args.json:  # machine-read by the app: English keys, never translated
        edits = load_json(SubtitleEdits, wd.subs(args.id)) if wd.subs(args.id).exists() else None
        try:
            cues = subtitle_cues(clip_words(wd, recipe.spans), edits, language=wd.language(),
                                 speakers=speakers_for(wd, moment.speakers))
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        print(json.dumps({"voices": wd.meta("transcribe").get("source") != "voice",  # false: a mic track, all streamer
                          "cues": [{"ats": list(c.ats), "text": c.text, "whisper": c.whisper, "state": c.state,
                                    "streamer": c.streamer, "voice": c.voice} for c in cues]}, ensure_ascii=False))
        return 0
    for ws in clip_segments(wd, recipe.spans):
        print(" ".join(f"{w.start:.2f}:{w.word.strip()}" for w in ws))
    return 0


def _cmd_words(args, wd: WorkDir) -> int:
    # One sentence per line, whole even when it straddles the period: cuts fall between them.
    for seg in load_transcript(wd.transcript):
        if seg.end > args.start and seg.start < args.end:
            words = " ".join(f"{w.start:.2f}:{w.word.strip()}" for w in seg.words)
            print(f"[{seg.start:.2f}-{seg.end:.2f}] {words}")
    return 0


def _cmd_cliptime(args, wd: WorkDir) -> int:
    # Output lines are machine-read by the skill: English, never translated.
    spans = load_json(Recipe, wd.recipe(args.id)).spans
    total = sum(s.end - s.start for s in spans)
    lines = []
    for raw in args.times:
        try:
            t = parse_clip_time(raw)
        except ValueError:
            t = None
        hit = clip_to_vod(t, spans) if t is not None else None
        if hit is None:
            why = (tr(f"« {raw} » n'est pas un temps de clip (ex. 12, 0:12.5)", f"\"{raw}\" is not a clip time (e.g. 12, 0:12.5)")
                   if t is None else tr(f"{raw} dépasse la fin du clip", f"{raw} is past the end of the clip"))
            print(f"{why} - " + tr(f"durée du clip : {total:.2f} s", f"clip length: {total:.2f} s"), file=sys.stderr)
            return 2
        vod, i = hit
        line = f"{raw} -> {vod:.2f} s (part {i + 1} of {len(spans)})"
        acc = 0.0
        for k, s in enumerate(spans[:-1]):  # a cut sits between part k+1 and part k+2
            acc += s.end - s.start
            if abs(t - acc) <= 0.05:
                line += f" at a cut (part {k + 1} ends {s.end:.2f} s)"
                break
        lines.append(line)
    print("\n".join(lines))
    print(f"clip length: {total:.2f} s")
    return 0


def _cmd_check(args, wd: WorkDir) -> int:
    # Says so on success: a silent check left Claude unsure it had run.
    if args.kind == "moments":
        ml = _load_moments(wd)
        if ml is None:
            return 2
        bare = [m.id for m in ml.moments if wd.is_done("transcribe") and not coverage.is_covered(wd, m.start, m.end)]
        if bare:
            print(tr(f"moment(s) {', '.join(map(str, bare))} hors de la partie transcrite : lancer `factory cover` d'abord",
                     f"moment(s) {', '.join(map(str, bare))} outside the transcribed part: run `factory cover` first"),
                  file=sys.stderr)
            return 2
        print(f"OK: {len(ml.moments)} moments")
        return 0
    if args.id is None:
        print(tr("check recipe|layout|subs : id requis", "check recipe|layout|subs: id required"), file=sys.stderr)
        return 2
    # kind -> (model, path of the file, extra checks on the loaded object)
    model, path, extra = {
        "recipe": (Recipe, wd.recipe, lambda obj: recipe_problems(wd, obj)),
        "layout": (Layout, wd.layout, lambda obj: []),
        "subs": (SubtitleEdits, wd.subs, lambda obj: _subs_problems(wd, args.id, obj)),
    }[args.kind]
    problems = extra(load_json(model, path(args.id)))
    for p in problems:
        print(p, file=sys.stderr)
    if problems:
        return 2
    print("OK")
    return 0


def _cmd_prefs(args, wd: WorkDir) -> int:
    print(wd.prefs().model_dump_json(indent=2))
    print(f"snapshot: {'yes' if wd.preferences.exists() else 'no'}")
    return 0


def _cmd_cover(args, wd: WorkDir) -> int:
    pieces = coverage.cover(wd, args.start, args.end)
    for a, b in pieces:
        print(f"transcribed: {a:.1f}-{b:.1f}")
    if not pieces:
        print("covered")
    return 0


def _cmd_retranscribe(args, wd: WorkDir) -> int:
    if not wd.transcript.exists() or not wd.audio_mix.exists():
        print(tr("transcription absente : lancer `prepare` d'abord", "transcript missing: run `prepare` first"), file=sys.stderr)
        return 2
    new = retranscribe_window(wd.audio_mix, args.start, args.end, args.gain, language=wd.language())
    data = json.loads(wd.transcript.read_text(encoding="utf-8"))
    data["segments"] = merge_window(data["segments"], new, args.start, args.end)
    wd.transcript.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    for seg in new:
        print(f"{seg['start']:.1f}-{seg['end']:.1f} {seg['text']}")
    return 0


def _cmd_frames(args, wd: WorkDir) -> int:
    if args.end <= args.start or args.every <= 0:
        print(tr("frames : début < fin et --every > 0 requis", "frames: start < end and --every > 0 required"), file=sys.stderr)
        return 2
    out = wd.dir / "frames" / f"{args.start:.0f}-{args.end:.0f}"
    for path, first, last in frame_sheets(wd.vod, args.start, args.end, args.every, out):
        print(tr(f"{path} : de {first:.0f} s à {last:.0f} s (une image toutes les {args.every:g} s, heure VOD sur chaque image)",
                 f"{path}: from {first:.0f} s to {last:.0f} s (one frame every {args.every:g} s, VOD time on each frame)"))
    return 0


def _cmd_demo_snapshot(args, wd: WorkDir) -> int:
    try:
        dest, warning = demo.snapshot(wd, args.dest or demo.DEMO_DIR, _preview_progress)
    except demo.DemoError as e:
        print(str(e), file=sys.stderr)
        return 2
    if warning:
        print(warning, file=sys.stderr)
    print(tr(f"Snapshot de démo : {dest}", f"Demo snapshot: {dest}"))
    return 0


def _cmd_demo_render(args) -> int:
    ids = _parse_ids(args.ids, "--ids")
    if ids is None:
        return 2
    try:
        clips = demo.render_demo(args.dir or demo.DEMO_DIR, ids or None, prefs_file=args.prefs)
    except (demo.DemoError, SchemaError, RenderError, OutputError) as e:
        print(str(e), file=sys.stderr)
        return 2
    except FfmpegError as e:
        print(str(e), file=sys.stderr)
        return 1
    for clip in clips:  # render names clips <id:02d>_<title>.mp4
        print(f"clip {int(clip.stem.split('_')[0])}: {clip}")
        if args.open:
            open_path(clip)
    return 0


# Commands that run without a VOD.
_NO_VOD_COMMANDS = {"demo-render": _cmd_demo_render}

COMMANDS = {"prepare": _cmd_prepare, "layouts": _cmd_layouts, "page": _cmd_page, "moments": _cmd_moments,
            "extract": _cmd_extract, "prefs": _cmd_prefs, "render": _cmd_render, "check": _cmd_check, "subs": _cmd_subs, "words": _cmd_words,
            "retranscribe": _cmd_retranscribe, "cliptime": _cmd_cliptime, "frames": _cmd_frames,
            "demo-snapshot": _cmd_demo_snapshot, "clips": _cmd_clips, "retire": _cmd_retire,
            "retitle": _cmd_retitle, "diff": _cmd_diff, "edit": _cmd_edit, "trim-moment": _cmd_trim_moment, "cover": _cmd_cover, "history": _cmd_history, "prune-subs": _cmd_prune_subs}


_FORCE_STEPS = {"prepare": STEPS, "layouts": ["layouts"]}


def _force_utf8() -> None:
    """French text and accented JSON must survive a Windows console code page when output is a pipe."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass  # not a TextIOWrapper, or already closed


def main(argv: list[str] | None = None, work_root: Path | None = None) -> int:
    _force_utf8()
    args = build_parser().parse_args(argv)
    valid = _FORCE_STEPS.get(args.cmd)
    bad = [f for f in getattr(args, "force", []) if valid is not None and f not in valid]
    if bad:
        print(tr(f"--force : étape inconnue « {bad[0]} ». Étapes valides : {', '.join(valid)}",
                 f"--force: unknown step \"{bad[0]}\". Valid steps: {', '.join(valid)}"), file=sys.stderr)
        return 2
    if args.cmd in _NO_VOD_COMMANDS:
        return _NO_VOD_COMMANDS[args.cmd](args)
    vod = local_path(args.vod)
    if not vod.exists():
        print(tr(f"VOD introuvable : {vod}", f"VOD not found: {vod}"), file=sys.stderr)
        return 2
    if args.cmd == "duration":
        print(media.probe(vod).duration)
        return 0
    # Only prepare makes a cache: the other commands need one and must not leave an empty one behind.
    wd = WorkDir(vod, root=work_root) if args.cmd == "prepare" else WorkDir.existing(vod, root=work_root)
    if wd is None and args.cmd == "history" and args.action == "finish":
        return 0  # nothing was ever prepared, so there is no history to close
    if wd is None:
        print(tr("pas de cache pour cette VOD : lancer `prepare` d'abord", "no cache for this VOD: run `prepare` first"),
              file=sys.stderr)
        return 2
    try:
        return COMMANDS[args.cmd](args, wd)
    except SchemaError as e:
        print(str(e), file=sys.stderr)
        return 2
    except FfmpegError as e:
        print(str(e), file=sys.stderr)
        return 1
