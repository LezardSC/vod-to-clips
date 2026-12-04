"""The `prepare` pipeline: every mechanical step before the selection agent."""

import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from . import align, chat, coverage, hints, media, timeline, transcribe, transcript
from .lang import lang, tr
from .paths import WorkDir, write_atomic

# Shown on stderr while a step runs: the GUI turns these lines into live progress.
_STEP_LABELS = {
    "probe": ("Analyse de la vidéo", "Analysing the video"),
    "audio": ("Extraction de l'audio", "Extracting the audio"),
    "loudness": ("Analyse du volume sonore", "Measuring the loudness"),
    "transcribe": ("Transcription (la plus longue étape, le premier lancement télécharge aussi le modèle)",
                   "Transcription (the longest step; the first run also downloads the model)"),
    "chat": ("Récupération du chat Twitch", "Fetching the Twitch chat"),
    "align": ("Alignement avec le live Twitch", "Aligning with the Twitch live"),
    "hints": ("Repérage des moments forts", "Spotting highlights"),
    "timeline": ("Construction de la chronologie", "Building the timeline"),
}


def step_label(step: str) -> str:
    return tr(*_STEP_LABELS[step])


class RangeError(ValueError):
    """The part of the VOD asked for does not fit in it."""


STEPS = ["probe", "audio", "loudness", "transcribe", "chat", "align", "hints", "timeline"]
HOP = 0.5


def _save_db(path: Path, db: np.ndarray) -> None:
    path.write_text(json.dumps({"hop": HOP, "db": [round(float(x), 1) for x in db]}))


def load_db(path: Path) -> tuple[np.ndarray, float]:
    """The loudness envelope and the hop (seconds per value) it was saved with."""
    data = json.loads(path.read_text())
    return np.array(data["db"], dtype=np.float32), data.get("hop", HOP)


# State layout of the two chat steps (each entry has one meaning):
#   chat  = the raw chat download: {enabled, vod_id, twitch} or {enabled: False, reason[, twitch]}
#   align = the offset and the aligned messages: {offset, messages, manual, ...} or {skipped: True, reason}
# Older caches stored the offset and the message count in `chat` and a bare `skipped` in `align`;
# chat_status() reads both shapes, so they are never recomputed because of the change.

def chat_status(wd: WorkDir) -> dict:
    """What the rest of the pipeline needs to know about the chat: enabled, reason, offset, messages."""
    c, a = wd.meta("chat"), wd.meta("align")
    skipped = bool(a.get("skipped"))
    enabled = bool(c.get("enabled")) and not skipped
    out = {"enabled": enabled, "vod_id": c.get("vod_id"), "twitch": c.get("twitch")}
    if not enabled:
        out["reason"] = a.get("reason") or c.get("reason")
        return out
    out["offset"] = a["offset"] if "offset" in a else c.get("offset")
    out["messages"] = a["messages"] if "messages" in a else c.get("messages", 0)
    return out


def _stale_chat_step(wd: WorkDir, twitch: str | None, offset: float | None) -> str | None:
    """A re-run with a new link or a manual offset must redo the chat (or only the alignment)."""
    if not wd.is_done("chat"):
        return None
    st = wd.meta("chat")
    if twitch and st.get("twitch") != twitch:
        return "chat"
    if offset is not None and st.get("twitch") and chat_status(wd).get("offset") != offset:
        return "align" if st.get("vod_id") and wd.chat_raw.exists() else "chat"
    return None


@dataclass
class _Run:
    vod: Path
    wd: WorkDir
    twitch: str | None
    offset: float | None
    info: media.VodInfo | None = None
    language: str | None = None  # the VOD's recorded language, kept when an earlier step forces a new transcript

    def selection(self) -> tuple[float, float]:
        """The part to transcribe and to show the selector: the streamer's range, else the whole VOD."""
        return self.wd.selection() or (0.0, self.info.duration)

    @property
    def two_tracks(self) -> bool:
        return self.info.audio_streams >= 2


def _step_probe(r: _Run) -> dict:
    r.wd.info.write_text(json.dumps(asdict(media.probe(r.vod))))
    return {}


def _step_audio(r: _Run) -> dict:
    media.extract_audio(r.vod, r.wd.audio_mix, stream=0)
    if r.two_tracks:
        media.extract_audio(r.vod, r.wd.audio_voice, stream=1)
    return {}


def _step_loudness(r: _Run) -> dict:
    _save_db(r.wd.loudness, media.loudness(r.wd.audio_mix, HOP))
    if r.two_tracks:
        _save_db(r.wd.voice_loudness, media.loudness(r.wd.audio_voice, HOP))
    return {}


def _step_transcribe(r: _Run) -> dict:
    src = r.wd.audio_voice if r.two_tracks else r.wd.audio_mix
    media.normalize_speech(src, r.wd.audio_speech)
    language = r.language or lang()
    start, end = r.selection()
    whole = (start, end) == (0.0, r.info.duration)
    span = {} if whole else {"start": start, "end": end}  # the whole VOD as before: the transcript streams to disk
    device = transcribe.transcribe(r.wd.audio_speech, r.wd.transcript, language=language, **span)
    return {"source": "voice" if r.two_tracks else "mix", "device": device, "normalized": True, "language": language,
            "intervals": [[start, end]]}


def _step_chat(r: _Run) -> dict:
    """Download the raw chat of the Twitch VOD, or record why there is none."""
    if not r.twitch:
        return {"enabled": False, "reason": tr("pas de lien Twitch fourni", "no Twitch link given")}
    vod_id = chat.parse_vod_id(r.twitch)
    if vod_id is None:
        return {"enabled": False, "reason": tr(f"lien Twitch non reconnu : {r.twitch}", f"Twitch link not recognised: {r.twitch}"), "twitch": r.twitch}
    try:
        chat.download_chat(vod_id, r.wd.chat_raw)
    except chat.ChatUnavailable as e:
        return {"enabled": False, "reason": str(e), "twitch": r.twitch}
    return {"enabled": True, "vod_id": vod_id, "twitch": r.twitch}


def _find_offset(r: _Run, vod_id: str) -> dict:
    if r.offset is not None:
        return {"offset": r.offset, "confidence": None, "manual": True}
    try:
        chat.download_audio(vod_id, r.wd.twitch_audio)
        res = align.find_offset(r.wd.audio_mix, r.wd.twitch_audio)
        return {**asdict(res), "manual": False}
    except (chat.ChatUnavailable, media.FfmpegError) as e:  # no usable Twitch audio: the VOD goes on without chat
        return {"offset": None, "ok": False, "error": str(e)}


def _step_align(r: _Run) -> dict:
    """Find the offset between the local file and the Twitch VOD and write the aligned messages."""
    wd = r.wd
    st = wd.meta("chat")
    if not st.get("enabled") or not st.get("vod_id") or not wd.chat_raw.exists():
        wd.chat.write_text("[]")
        return {"skipped": True, "reason": st.get("reason")}
    result = _find_offset(r, st["vod_id"])
    wd.offset.write_text(json.dumps(result))
    if result.get("offset") is None or result.get("ok") is False:
        wd.chat.write_text("[]")
        reason = result.get("error") or tr(f"recalage audio incertain (confiance {result.get('confidence', 0):.2f})",
                                            f"uncertain audio alignment (confidence {result.get('confidence', 0):.2f})")
        return {"skipped": True, "reason": reason}
    msgs = chat.load_chat(wd.chat_raw, result["offset"], r.info.duration)
    chat.save_messages(wd.chat, msgs)
    return {**result, "messages": len(msgs)}


def _step_hints(r: _Run) -> dict:
    loud, hop = load_db(r.wd.loudness)
    voice = load_db(r.wd.voice_loudness)[0] if r.two_tracks else None
    start, end = r.selection()
    hs = [h for h in hints.compute(loud, hop, chat.load_messages(r.wd.chat), voice) if start <= h.t < end]
    r.wd.hints.write_text(json.dumps([asdict(h) for h in hs]))
    return {"count": len(hs), "range": [start, end]}


def _step_timeline(r: _Run) -> dict:
    loud, hop = load_db(r.wd.loudness)
    hs = [hints.Hint(**h) for h in json.loads(r.wd.hints.read_text())]
    start, end = r.selection()
    paths = timeline.write_chunks(r.wd.timeline_dir, transcript.load(r.wd.transcript), loud, hop,
                                  chat.load_messages(r.wd.chat), hs, start=start, end=end)
    return {"chunks": len(paths), "range": [start, end]}


_STEP_FUNCS = {"probe": _step_probe, "audio": _step_audio, "loudness": _step_loudness,
               "transcribe": _step_transcribe, "chat": _step_chat, "align": _step_align,
               "hints": _step_hints, "timeline": _step_timeline}
assert list(_STEP_FUNCS) == STEPS


def clock(t: float) -> str:
    s = int(round(t))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _check_span(span: tuple[float | None, float | None], duration: float) -> tuple[float, float]:
    start = 0.0 if span[0] is None else float(span[0])
    end = duration if span[1] is None else float(span[1])
    if not 0 <= start < end <= duration + 0.5:
        raise RangeError(tr(f"partie demandée invalide ({clock(start)} → {clock(end)}) : la VOD dure {clock(duration)}",
                            f"invalid part asked for ({clock(start)} → {clock(end)}): the VOD lasts {clock(duration)}"))
    return start, min(end, duration)


def _grow(r: _Run) -> None:
    """A VOD transcribed before: transcribe what the selection adds (never redoing a word), and rebuild the hints
    and timeline when the selection moved."""
    wd, (start, end) = r.wd, r.selection()
    if wd.is_done("transcribe") and coverage.missing(coverage.covered(wd), start, end):
        print(f"{step_label('transcribe')}…", file=sys.stderr, flush=True)
        coverage.cover(wd, start, end)
    for step in ("hints", "timeline"):
        if wd.is_done(step) and wd.meta(step).get("range", [0.0, r.info.duration]) != [start, end]:
            wd.reset(step)


def run(vod: Path, wd: WorkDir, twitch: str | None, offset: float | None, force: list[str],
        span: tuple[float | None, float | None] | None = None, instructions: str | None = None) -> dict:
    """`span`: the part to process (None ends = start / end of the VOD); None keeps the earlier choice.
    `instructions`: the streamer's instructions for the agents; None keeps the earlier ones."""
    stale = _stale_chat_step(wd, twitch, offset)
    if stale:
        force = [*force, stale]
    # Only an explicit `--force transcribe` changes a prepared VOD's language (to the current setting).
    kept = wd.language() if wd.is_done("transcribe") and "transcribe" not in force else None
    for step in force:
        if step in STEPS:
            for later in STEPS[STEPS.index(step):]:
                wd.reset(later)

    r = _Run(vod, wd, twitch, offset, language=kept)
    for step in STEPS:
        if not wd.is_done(step):
            print(f"{step_label(step)}…", file=sys.stderr, flush=True)
            meta = _STEP_FUNCS[step](r)
            wd.mark_done(step, **meta)
        if step == "probe":
            r.info = media.VodInfo.load(wd.info)
            if span is not None and span != (None, None):
                wd.set_selection(*_check_span(span, r.info.duration))
            if instructions and instructions.strip():
                write_atomic(wd.instructions, instructions)
        elif step == "loudness":
            _grow(r)  # before `transcribe`, so a new range is transcribed piece by piece, not from scratch

    return {"info": asdict(r.info), "transcribe": wd.meta("transcribe"), "chat": chat_status(wd),
            "hints": wd.meta("hints").get("count"), "chunks": wd.meta("timeline").get("chunks"),
            "selection": wd.selection()}


def summary(s: dict) -> str:
    info, c = s["info"], s["chat"]
    mins = info["duration"] / 60
    lines = [
        tr(f"VOD : {mins:.0f} min, {info['width']}x{info['height']}, {info['audio_streams']} piste(s) audio",
           f"VOD: {mins:.0f} min, {info['width']}x{info['height']}, {info['audio_streams']} audio track(s)"),
        tr(f"Transcription : {'piste micro' if s['transcribe'].get('source') == 'voice' else 'piste mixée'}"
           f" ({s['transcribe'].get('device', '?')})",
           f"Transcription: {'microphone track' if s['transcribe'].get('source') == 'voice' else 'mixed track'}"
           f" ({s['transcribe'].get('device', '?')})"),
        (tr(f"Chat : {c.get('messages', 0)} messages, décalage {c['offset']:.1f} s",
            f"Chat: {c.get('messages', 0)} messages, offset {c['offset']:.1f} s") if c.get("enabled")
         else tr(f"Chat : désactivé ({c.get('reason')})", f"Chat: disabled ({c.get('reason')})")),
        tr(f"Indices : {s['hints']} — chronologie : {s['chunks']} fichier(s)",
           f"Hints: {s['hints']} — timeline: {s['chunks']} file(s)"),
    ]
    sel = s.get("selection")
    if sel and (sel[0] > 0 or sel[1] < info["duration"]):
        lines.append(tr(f"Partie traitée : {clock(sel[0])} → {clock(sel[1])}",
                        f"Processed part: {clock(sel[0])} → {clock(sel[1])}"))
    return "\n".join(lines)
