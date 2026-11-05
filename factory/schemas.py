"""Pydantic models for every JSON decision file exchanged with agents."""

import json
from pathlib import Path
from typing import Annotated, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .config import MAX_CLIP_SECONDS, MAX_MOMENT_SECONDS, MAX_SPANS, MIN_POPUP_SECONDS


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


MomentType = Literal["joke_pause", "big_reaction", "personal", "gameplay", "other"]
Scene = Literal["cam_content", "facecam", "content_only"]


class Box(_M):
    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h


class Span(_M):
    start: float
    end: float

    @model_validator(mode="after")
    def _order(self):
        if self.end <= self.start:
            raise ValueError(f"span end {self.end} must be after start {self.start}")
        return self


class SpeakerSpan(Span):
    speaker: Literal["streamer", "content"]


class Moment(_M):
    id: int
    start: float
    end: float
    type: MomentType
    summary: str
    hook: str
    excerpt: str
    reason: str
    speakers: list[SpeakerSpan] = []

    @model_validator(mode="after")
    def _duration(self):
        d = self.end - self.start
        if not 0 < d <= MAX_MOMENT_SECONDS:
            raise ValueError(f"moment {self.id}: duration {d:.1f}s must be in (0, {MAX_MOMENT_SECONDS:.0f}]")
        return self


class MomentList(_M):
    vod: str
    moments: list[Moment]

    @model_validator(mode="after")
    def _unique(self):
        ids = [m.id for m in self.moments]
        if len(ids) != len(set(ids)):
            raise ValueError("moment ids must be unique")
        return self


class Layout(_M):
    moment_id: int
    scene: Scene
    cam: Box | None = None
    face: Box | None = None
    content: Box | None = None
    exclude: list[Box] = []
    confidence: float

    @model_validator(mode="after")
    def _required(self):
        if self.scene == "cam_content" and (self.cam is None or self.content is None):
            raise ValueError("scene cam_content requires cam and content boxes")
        if self.scene == "facecam" and self.face is None:
            raise ValueError("scene facecam requires a face box")
        if self.scene == "content_only" and self.content is None:
            raise ValueError("scene content_only requires a content box")
        return self


class Zoom(Span):
    target: Literal["face", "content"] = "face"  # "face": cut to the streamer's cam; "content": magnify `focus`
    focus: Box | None = None                       # content zoom: region of the content (1920x1080 source pixels)

    @model_validator(mode="after")
    def _order(self):
        if self.end <= self.start:
            raise ValueError(f"zoom end {self.end} must be after start {self.start}")
        if self.target == "content" and self.focus is None:
            raise ValueError(f"zoom {self.start}-{self.end}: a content zoom needs a focus box")
        if self.target == "face" and self.focus is not None:
            raise ValueError(f"zoom {self.start}-{self.end}: only a content zoom takes a focus box")
        return self


class ChatPopup(_M):
    comment_id: str
    at: float
    duration: float = 4.0

    @model_validator(mode="after")
    def _duration(self):
        if self.duration < MIN_POPUP_SECONDS:
            raise ValueError(f"popup {self.comment_id}: duration {self.duration}s must be at least {MIN_POPUP_SECONDS:.0f}s")
        return self


class Recipe(_M):
    moment_id: int
    spans: list[Span]
    zooms: list[Zoom] = []
    hook: str
    hook_duration: float = 3.0
    popups: list[ChatPopup] = []
    post_title: str
    post_description: str
    # Preference rules the streamer explicitly asked to break for this clip (docs/2026-11-02-preferences-design.md §5).
    waived: list[Literal["zooms", "cuts", "popups", "hook"]] = []

    def total(self) -> float:
        return sum(s.end - s.start for s in self.spans)

    def _inside(self, t: float) -> bool:
        return any(s.start <= t <= s.end for s in self.spans)

    @model_validator(mode="after")
    def _rules(self):
        if not 1 <= len(self.spans) <= MAX_SPANS:
            raise ValueError(f"spans: need 1 to {MAX_SPANS} kept spans (max {MAX_SPANS - 1} cuts), got {len(self.spans)}")
        for a, b in zip(self.spans, self.spans[1:]):
            if b.start < a.end:
                raise ValueError("spans must be sorted and non-overlapping")
        if self.total() > MAX_CLIP_SECONDS:
            raise ValueError(f"total kept duration {self.total():.1f}s exceeds {MAX_CLIP_SECONDS:.0f}s")
        for z in self.zooms:
            if not (self._inside(z.start) and self._inside(z.end)):
                raise ValueError(f"zoom {z.start}-{z.end} is not inside a kept span")
        for p in self.popups:
            if not self._inside(p.at):
                raise ValueError(f"popup {p.comment_id} at {p.at} is not inside a kept span")
        if len(set(self.waived)) != len(self.waived):
            raise ValueError("waived: each rule at most once")
        return self


class SubFix(_M):
    at: float  # start time (VOD seconds) of the transcript word to replace
    text: str = Field(min_length=1)


class SubVoice(_M):
    at: float  # start time (VOD seconds) of the transcript word
    voice: Literal["streamer", "content"]  # whose voice the word is, whatever the moment's speaker labels say


class SubtitleEdits(_M):
    moment_id: int
    fixes: list[SubFix] = []
    censor: list[float] = []  # start times of words to censor
    drop: list[float] = []  # start times of words to remove (merged into a neighbouring fix)
    voice: list[SubVoice] = []  # words whose speaker (streamer / content, so the highlight colour) was set by hand
    streamer: list[float] = []  # start times of words the streamer edited by hand (any action, clearing included); the renderer ignores it


class TrimEdit(_M):
    op: Literal["trim"]
    start: float = 0.0  # seconds the start moves; positive = later
    end: float = 0.0  # seconds the end moves; positive = later


class WordEdit(_M):
    op: Literal["word"]
    at: float  # first start of the cue the edit applies to
    action: Literal["fix", "censor", "uncensor", "drop", "add_after", "add_before", "reset", "set_streamer", "set_content"]
    text: str | None = None  # required for fix / add_after / add_before


class WordsEdit(_M):
    """Several word edits applied in order: one render, one undo step."""
    op: Literal["words"]
    edits: list[WordEdit] = Field(min_length=1)


class TextEdit(_M):
    op: Literal["text"]
    field: Literal["hook", "post_title", "post_description"]
    text: str


ClipEdit = Annotated[TrimEdit | WordEdit | WordsEdit | TextEdit, Field(discriminator="op")]


class ClipEditRequest(_M):
    edit: ClipEdit


class SchemaError(Exception):
    pass


T = TypeVar("T", bound=BaseModel)


def load_json(model: type[T], path: Path) -> T:
    try:
        raw = Path(path).read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("cp1252")  # agents on Windows sometimes write the platform default encoding
        data = json.loads(text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise SchemaError(f"{path}: cannot read JSON: {e}") from e
    try:
        return model.model_validate(data)
    except ValidationError as e:
        lines = [f"{path}: invalid {model.__name__}"]
        for err in e.errors():
            loc = ".".join(str(p) for p in err["loc"]) or "(root)"
            lines.append(f"  - {loc}: {err['msg']}")
        raise SchemaError("\n".join(lines)) from e


class ClipFiles(_M):
    """The published clip; `recipe`/`subs` are the snapshot taken when it was published.
    Records written before 0.4.1 also hold `txt` and `safezone` (no longer published): ignored."""
    model_config = ConfigDict(extra="ignore")
    mp4: str
    recipe: dict | None = None
    subs: dict | None = None


class RenderedClips(_M):
    """What `render` has published for a VOD, by moment id (rendered.json)."""
    clips: dict[int, ClipFiles] = {}
