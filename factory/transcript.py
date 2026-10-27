"""Transcript data model and loader (light: no Whisper or CUDA import)."""

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Word:
    start: float
    end: float
    word: str
    prob: float


@dataclass
class Segment:
    start: float
    end: float
    text: str
    words: list[Word]


def load(path: Path) -> list[Segment]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        Segment(s["start"], s["end"], s["text"], [Word(w["start"], w["end"], w["word"], w["prob"]) for w in s["words"]])
        for s in data["segments"]
    ]
