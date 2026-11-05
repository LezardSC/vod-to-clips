"""Apply one manual edit of the streamer (trim, subtitle word, hook/title/description) to a clip's files.

Nothing is rendered here. Every check runs before the first write, so a refused edit leaves every file as it was.
"""

import json
from typing import Literal

from pydantic import ValidationError

from .checks import vod_duration
from .config import MAX_CLIP_SECONDS, MAX_MOMENT_SECONDS
from .lang import tr
from .paths import WorkDir, write_atomic
from .revision import prune_subs
from .schemas import (ClipEdit, SubVoice, Moment, MomentList, Recipe, SchemaError, Span, SpeakerSpan, SubFix, SubtitleEdits,
                      TextEdit, TrimEdit, WordEdit, WordsEdit, load_json)
from .subtitles import MATCH_TOL, Cue, censor_word, clip_words, subtitle_cues, word_at

MIN_KEPT_SECONDS = 0.5  # a trim never leaves less than this of the edge's span

Next = Literal["render", "retitle", "none"]


class EditError(Exception):
    """The edit is refused; the message is for the streamer."""


def _pydantic_message(e: ValidationError) -> str:
    return "; ".join(err["msg"].removeprefix("Value error, ") for err in e.errors())


def _dump(model) -> str:
    return model.model_dump_json(indent=2)


# --- trim -----------------------------------------------------------------------------------------------------

def _follow_speakers(speakers: list[SpeakerSpan], old: tuple[float, float], new: tuple[float, float]) -> list[SpeakerSpan]:
    """The labels when the window goes from `old` to `new`. A label is only read by time, so shrinking keeps them all
    (going back restores the clip as it was); growing extends the label that touched the bound."""
    out = [s.model_copy() for s in speakers]
    if out and new[0] < old[0]:
        first = min(out, key=lambda s: s.start)
        if first.start <= old[0] + MATCH_TOL:
            first.start = min(first.start, new[0])
    if out and new[1] > old[1]:
        last = max(out, key=lambda s: s.end)
        if last.end >= old[1] - MATCH_TOL:
            last.end = max(last.end, new[1])
    return out


def _moved_edges(first: Span, last: Span, edit: TrimEdit, length: float) -> tuple[float, float]:
    """Where the edit puts the start of `first` and the end of `last` (the same span in a one-part clip), clamped to
    the VOD; refused when a part would keep too little."""
    start = min(max(first.start + edit.start, 0.0), length)
    end = min(max(last.end + edit.end, 0.0), length)
    first_end, last_start = (end, start) if first is last else (first.end, last.start)
    if edit.start and start >= first_end - MIN_KEPT_SECONDS:
        raise EditError(tr("le début ne peut pas passer si près de la fin", "the start cannot go that close to the end"))
    if edit.end and end <= last_start + MIN_KEPT_SECONDS:
        raise EditError(tr("la fin ne peut pas passer si près du début", "the end cannot go that close to the start"))
    return start, end


def _moved_moment(moment: Moment, start: float, end: float) -> Moment:
    if end - start > MAX_MOMENT_SECONDS:
        raise EditError(tr(f"moment trop long : {end - start:.1f} s, {MAX_MOMENT_SECONDS:.0f} s au maximum",
                           f"moment too long: {end - start:.1f} s, {MAX_MOMENT_SECONDS:.0f} s at most"))
    speakers = _follow_speakers(moment.speakers, (moment.start, moment.end), (start, end))
    try:
        return Moment.model_validate({**moment.model_dump(), "start": start, "end": end,
                                      "speakers": [s.model_dump() for s in speakers]})
    except ValidationError as e:
        raise EditError(tr(f"découpe refusée : {_pydantic_message(e)}", f"trim refused: {_pydantic_message(e)}")) from e


def _find_moment(ml: MomentList, moment_id: int) -> Moment:
    moment = next((m for m in ml.moments if m.id == moment_id), None)
    if moment is None:
        raise EditError(tr(f"moment {moment_id} inconnu", f"unknown moment {moment_id}"))
    return moment


def _write_moment(wd: WorkDir, ml: MomentList, new: Moment, old: Moment) -> None:
    """Save the moved moment. A layout computed for its old window goes on counting for the new one (a trim keeps the
    layout): `factory layouts` would otherwise re-detect it, losing any correction."""
    write_atomic(wd.moments, _dump(MomentList(vod=ml.vod, moments=[new if m.id == new.id else m for m in ml.moments])))
    src = wd.layout_src(new.id)
    if src.exists() and json.loads(src.read_text(encoding="utf-8")) == {"start": old.start, "end": old.end}:
        write_atomic(src, json.dumps({"start": new.start, "end": new.end}))


def _trim(wd: WorkDir, moment_id: int, edit: TrimEdit) -> Next:
    recipe = load_json(Recipe, wd.recipe(moment_id))
    ml = load_json(MomentList, wd.moments)
    moment = _find_moment(ml, moment_id)
    if wd.subs(moment_id).exists():
        load_json(SubtitleEdits, wd.subs(moment_id))  # an unreadable file must fail before anything is written
    spans = [s.model_copy() for s in recipe.spans]
    first, last = spans[0], spans[-1]
    start, end = _moved_edges(first, last, edit, vod_duration(wd))
    if (start, end) == (first.start, last.end):
        return "none"
    moved_start, moved_end = start != first.start, end != last.end
    first.start, last.end = start, end
    total = sum(s.end - s.start for s in spans)
    if total > MAX_CLIP_SECONDS:
        raise EditError(tr(f"clip trop long : {total:.1f} s, {MAX_CLIP_SECONDS:.0f} s au maximum",
                           f"clip too long: {total:.1f} s, {MAX_CLIP_SECONDS:.0f} s at most"))

    # A span may lie outside the moment's window (a passage the streamer had added): the window does not follow it.
    def in_window(s: Span) -> bool:
        return s.start < moment.end and s.end > moment.start

    new_moment = _moved_moment(moment, start if moved_start and in_window(first) else moment.start,
                               end if moved_end and in_window(last) else moment.end)
    try:
        new_recipe = Recipe.model_validate({**recipe.model_dump(), "spans": [s.model_dump() for s in spans]})
    except ValidationError as e:
        raise EditError(tr(f"découpe refusée : {_pydantic_message(e)}", f"trim refused: {_pydantic_message(e)}")) from e
    write_atomic(wd.recipe(moment_id), _dump(new_recipe))
    _write_moment(wd, ml, new_moment, moment)
    prune_subs(wd, moment_id)
    return "render"


def trim_moment(wd: WorkDir, moment_id: int, edit: TrimEdit) -> bool:
    """Move the edges of a proposed moment (validation, nothing rendered yet) in `moments.json`.

    The rules of `_trim`, on the moment's window. Returns whether the window changed; a refused edit writes nothing.
    """
    ml = load_json(MomentList, wd.moments)
    moment = _find_moment(ml, moment_id)
    window = Span(start=moment.start, end=moment.end)
    start, end = _moved_edges(window, window, edit, vod_duration(wd))
    if (start, end) == (moment.start, moment.end):
        return False
    _write_moment(wd, ml, _moved_moment(moment, start, end), moment)
    return True


# --- subtitle words -------------------------------------------------------------------------------------------

def _on_words(words, ats: tuple[float, ...]):
    """Whether an entry's time points at one of the words `ats`."""
    targets = {word_at(words, a) for a in ats}
    return lambda at: word_at(words, at) in targets


def _clear(edits: SubtitleEdits, ats: tuple[float, ...], words) -> SubtitleEdits:
    """`edits` without any fix, censor or drop entry on the words `ats`."""
    hit = _on_words(words, ats)
    return edits.model_copy(update={"fixes": [f for f in edits.fixes if not hit(f.at)],
                                    "censor": [a for a in edits.censor if not hit(a)],
                                    "drop": [a for a in edits.drop if not hit(a)]})


def _show(edits: SubtitleEdits, cue: Cue, text: str, words) -> SubtitleEdits:
    """The cue shows `text`: one fix on its first word, the other words dropped."""
    edits = _clear(edits, cue.ats, words)
    return edits.model_copy(update={"fixes": [*edits.fixes, SubFix(at=cue.ats[0], text=text)],
                                    "drop": [*edits.drop, *cue.ats[1:]]})


def _fix_span(words, language: str, cue: Cue) -> tuple[float, ...]:
    """The words a fix on `cue` covers: the cue as it is without any edit (elisions merge words, nothing else does)."""
    base = next((c for c in subtitle_cues(words, None, language=language) if c.ats[0] == cue.ats[0]), None)
    return base.ats if base else cue.ats


def _word_edit(edits: SubtitleEdits, cue: Cue, edit: WordEdit, language: str, words) -> SubtitleEdits:
    action, text = edit.action, (edit.text or "").strip()
    if action in ("fix", "add_after", "add_before") and not text:
        raise EditError(tr("il faut un texte pour ce mot", "this word needs a text"))
    if cue.state == "dropped" and action in ("fix", "censor", "uncensor", "add_after", "add_before"):
        raise EditError(tr("ce mot est supprimé : le rétablir d'abord", "this word is removed: restore it first"))
    if action in ("set_streamer", "set_content"):
        if cue.state == "dropped":
            raise EditError(tr("ce mot est supprimé : le rétablir d'abord", "this word is removed: restore it first"))
        hit = _on_words(words, cue.ats)
        voice = "streamer" if action == "set_streamer" else "content"
        kept = [v for v in edits.voice if not hit(v.at)]
        return edits.model_copy(update={"voice": [*kept, *(SubVoice(at=a, voice=voice) for a in cue.ats)]})
    if action == "fix":
        return _show(edits, cue, text, words)
    if action == "add_after":
        return _show(edits, cue, f"{cue.text} {text}", words)
    if action == "add_before":
        return _show(edits, cue, f"{text} {cue.text}", words)
    if action == "censor":
        if len(cue.ats) > 1:
            return _show(edits, cue, censor_word(cue.text), words)
        return edits.model_copy(update={"censor": [*edits.censor, cue.ats[0]]})
    if action == "uncensor":
        if cue.state == "auto":
            raise EditError(tr("ce mot est censuré par la liste automatique : il ne peut pas être rétabli",
                               "this word is censored by the automatic list: it cannot be restored"))
        if cue.state != "censored" and not (cue.state == "fixed" and "*" in cue.text):  # the latter: a censoring fix
            raise EditError(tr("ce mot n'est pas censuré", "this word is not censored"))
        hit = _on_words(words, cue.ats)
        out = edits.model_copy(update={"censor": [a for a in edits.censor if not hit(a)]})
        again = next(c for c in subtitle_cues(words, out, language=language) if c.ats == cue.ats)
        if again.state == "censored" or "*" in again.text:  # a censoring fix is left: remove it with the words it swallowed
            return _clear(out, _fix_span(words, language, cue), words)
        return out
    if action == "drop":
        cleared = _clear(edits, cue.ats, words)
        return cleared.model_copy(update={"drop": [*cleared.drop, *cue.ats]})
    if any(word_at(words, f.at) == word_at(words, cue.ats[0]) for f in edits.fixes):  # reset a fix with the words it swallowed
        edits = _clear(edits, _fix_span(words, language, cue), words)
    else:
        edits = _clear(edits, cue.ats, words)
    hit = _on_words(words, cue.ats)
    return edits.model_copy(update={"voice": [v for v in edits.voice if not hit(v.at)]})  # reset: the voice too


def _words(wd: WorkDir, moment_id: int, batch: list[WordEdit]) -> Next:
    """Apply the word edits in order, each on the result of the one before; the subs file is written once, at the end,
    so a refused edit leaves it as it was."""
    recipe = load_json(Recipe, wd.recipe(moment_id))
    path = wd.subs(moment_id)
    edits = load_json(SubtitleEdits, path) if path.exists() else SubtitleEdits(moment_id=moment_id)
    language = wd.language()
    words = clip_words(wd, recipe.spans)
    mic_track = wd.meta("transcribe").get("source") == "voice"
    new = edits
    for edit in batch:
        try:
            cues = subtitle_cues(words, new, language=language)
        except ValueError as e:
            raise EditError(str(e)) from e
        if edit.action in ("set_streamer", "set_content") and mic_track:
            raise EditError(tr("piste micro séparée : tous les mots sont ceux du streamer",
                               "separate mic track: every word is the streamer's"))
        target = word_at(words, edit.at)
        cue = next((c for c in cues if target is not None and c.ats[0] == words[target].start), None)
        if cue is None:
            raise EditError(tr(f"aucun sous-titre ne commence à {edit.at:.2f} s", f"no subtitle starts at {edit.at:.2f} s"))
        new = _word_edit(new, cue, edit, language, words)
        marked = list(new.streamer)
        marked += [a for a in cue.ats if a not in marked]
        new = new.model_copy(update={"streamer": sorted(marked)})
        try:
            new = SubtitleEdits.model_validate(new.model_dump())
            subtitle_cues(words, new, language=language)  # every entry must still point at a word of the clip
        except (ValidationError, ValueError) as e:
            raise EditError(str(e)) from e
    write_atomic(path, _dump(new))
    return "render"


# --- hook, title, description ---------------------------------------------------------------------------------

def _text(wd: WorkDir, moment_id: int, edit: TextEdit) -> Next:
    recipe = load_json(Recipe, wd.recipe(moment_id))
    if getattr(recipe, edit.field) == edit.text:
        return "none"
    update: dict = {edit.field: edit.text}
    if edit.field == "hook" and edit.text.strip() and not wd.prefs().editing.hook and "hook" not in recipe.waived:
        update["waived"] = [*recipe.waived, "hook"]  # the streamer asked for a hook the preferences turn off
    try:
        new = Recipe.model_validate({**recipe.model_dump(), **update})
    except ValidationError as e:
        raise EditError(_pydantic_message(e)) from e
    write_atomic(wd.recipe(moment_id), _dump(new))
    return "render" if edit.field == "hook" else "retitle"


def apply_edit(wd: WorkDir, moment_id: int, edit: ClipEdit) -> Next:
    """Apply `edit` to clip `moment_id`'s files; returns what the clip needs next (render, retitle, none)."""
    try:
        if isinstance(edit, TrimEdit):
            return _trim(wd, moment_id, edit)
        if isinstance(edit, WordEdit):
            return _words(wd, moment_id, [edit])
        if isinstance(edit, WordsEdit):
            return _words(wd, moment_id, edit.edits)
        return _text(wd, moment_id, edit)
    except SchemaError as e:
        raise EditError(str(e)) from e
