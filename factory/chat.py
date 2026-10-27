"""Twitch chat and VOD audio via TwitchDownloaderCLI, plus chat loading."""

import base64
import json
import re
import subprocess
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from .lang import tr
from . import config
from .paths import native_path

_VOD_URL = re.compile(r"twitch\.tv/videos/(\d+)")


class ChatUnavailable(Exception):
    pass


@dataclass
class ChatMessage:
    id: str
    t: float
    user: str
    display: str
    color: str | None
    badges: list[tuple[str, str]]
    fragments: list[tuple[str, str | None]]
    is_streamer: bool

    @property
    def body(self) -> str:
        return "".join(text for text, _ in self.fragments)

    def to_dict(self) -> dict:
        return asdict(self) | {"body": self.body}

    @classmethod
    def from_dict(cls, d: dict) -> "ChatMessage":
        d = {k: v for k, v in d.items() if k != "body"}
        d["badges"] = [tuple(b) for b in d["badges"]]
        d["fragments"] = [tuple(f) for f in d["fragments"]]
        return cls(**d)


def parse_vod_id(url: str) -> str | None:
    s = url.strip()
    if s.isdigit():
        return s
    m = _VOD_URL.search(s)
    return m.group(1) if m else None


def _run_downloader(args: list[str], out: Path, what: str) -> Path:
    exe = config.TWITCH_DOWNLOADER
    if exe is None:
        raise ChatUnavailable(tr("variable d'environnement TWITCH_DOWNLOADER non définie : "
                              "indique le chemin de TwitchDownloaderCLI.exe",
                              "TWITCH_DOWNLOADER environment variable not set: "
                              "give the path of TwitchDownloaderCLI.exe"))
    if not exe.exists():
        raise ChatUnavailable(tr(f"TwitchDownloaderCLI introuvable : {exe}", f"TwitchDownloaderCLI not found: {exe}"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    win_out = native_path(out)
    try:
        r = subprocess.run([str(exe), *args, "-o", win_out, "--collision", "Overwrite"],
                           capture_output=True, text=True, errors="replace")
    except OSError as e:
        raise ChatUnavailable(tr(f"impossible de lancer TwitchDownloaderCLI ({exe}) : {e.strerror or e}",
                                       f"cannot start TwitchDownloaderCLI ({exe}): {e.strerror or e}")) from e
    if r.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        tail = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["(no output)"]
        raise ChatUnavailable(tr(f"échec du téléchargement {what} : {tail[0]}", f"download of {what} failed: {tail[0]}"))
    return out


def download_chat(vod_id: str, out: Path) -> Path:
    return _run_downloader(["chatdownload", "--id", vod_id, "-E"], out, tr("du chat", "of the chat"))


def download_audio(vod_id: str, out: Path) -> Path:
    return _run_downloader(["videodownload", "--id", vod_id, "-q", config.TWITCH_AUDIO_QUALITY], out, tr("de l'audio Twitch", "of the Twitch audio"))


def save_messages(path: Path, msgs: list[ChatMessage]) -> None:
    Path(path).write_text(json.dumps([m.to_dict() for m in msgs], ensure_ascii=False), encoding="utf-8")


def load_messages(path: Path) -> list[ChatMessage]:
    """Messages written by save_messages; an empty list when the file does not exist."""
    if not Path(path).exists():
        return []
    return [ChatMessage.from_dict(d) for d in json.loads(Path(path).read_text(encoding="utf-8"))]


def load_chat(raw: Path, offset: float, duration: float | None = None) -> list[ChatMessage]:
    """Load comments as local-VOD-time messages. offset = twitch_time - local_time."""
    data = json.loads(Path(raw).read_text(encoding="utf-8"))
    streamer = ((data.get("streamer") or {}).get("login") or "").lower()
    msgs = []
    for c in data["comments"]:
        name = c["commenter"]["name"].lower()
        if name in config.CHAT_BOTS:
            continue
        t = c["content_offset_seconds"] - offset
        if t < 0 or (duration is not None and t > duration):
            continue
        m = c["message"]
        frags = [(f["text"], (f.get("emoticon") or {}).get("emoticon_id")) for f in (m.get("fragments") or [])]
        if not frags:
            frags = [(m.get("body", ""), None)]
        msgs.append(ChatMessage(
            id=c["_id"], t=float(t), user=name, display=c["commenter"]["display_name"],
            color=m.get("user_color"),
            badges=[(b["_id"], str(b["version"])) for b in (m.get("user_badges") or [])],
            fragments=frags, is_streamer=bool(streamer) and name == streamer,
        ))
    return msgs


@lru_cache(maxsize=4)
def _embedded(raw: Path) -> dict:
    return json.loads(Path(raw).read_text(encoding="utf-8")).get("embeddedData") or {}


def embedded_image(raw: Path, kind: Literal["emote", "badge", "third_party"], key: str) -> bytes | None:
    """Image bytes from the chat JSON's embeddedData.

    emote: first-party emote id; third_party: BTTV/FFZ/7TV emote name; badge: "<name>/<version>".
    """
    e = _embedded(Path(raw))
    if kind in ("emote", "third_party"):
        pool, field = ("firstParty", "id") if kind == "emote" else ("thirdParty", "name")
        hit = next((x for x in e.get(pool, []) if x[field] == key), None)
        return base64.b64decode(hit["data"]) if hit else None
    name, _, version = key.partition("/")
    badge = next((b for b in e.get("twitchBadges", []) if b["name"] == name), None)
    if not badge:
        return None
    v = badge["versions"].get(version)
    return base64.b64decode(v["bytes"]) if v else None


def third_party_names(raw: Path) -> set[str]:
    return {x["name"] for x in _embedded(Path(raw)).get("thirdParty", [])}
