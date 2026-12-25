"""Contracts for the motion-graphics engine (``motion_script.v1``).

A motion script is the complete, self-contained description of a kinetic
typography / motion-graphics film: a fixed canvas, a palette, and a list of
scenes that *tile* the runtime without gaps or overlaps. Every scene names one
template and carries only the words and numbers that template draws — layout,
easing, colour and timing offsets are the engine's job, so a script cannot ask
for a half-pixel margin or an easing curve nobody can reproduce.

The models live here (not in ``artifact_kit``) so the renderer, the rule-based
builder and the artifact registry validate against *one* definition. They are
plain pydantic and import nothing heavy; the Pillow renderer is a separate
module so contracts stay importable without image libraries.
"""

from __future__ import annotations

import itertools
import math
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TemplateKey = Literal[
    "title",
    "statement",
    "stat",
    "bars",
    "list",
    "compare",
    "quote",
    "steps",
    "chapter",
    "image",
    "outro",
]
TEMPLATE_KEYS: tuple[str, ...] = (
    "title",
    "statement",
    "stat",
    "bars",
    "list",
    "compare",
    "quote",
    "steps",
    "chapter",
    "image",
    "outro",
)

TransitionKind = Literal["cut", "dissolve", "dip", "wipe"]
TRANSITION_KINDS: tuple[str, ...] = ("cut", "dissolve", "dip", "wipe")

PaletteKey = Literal["midnight", "paper", "cobalt", "ember"]
PALETTE_KEYS: tuple[str, ...] = ("midnight", "paper", "cobalt", "ember")

#: Scenes shorter than this cannot finish an entrance before they are gone.
MIN_SCENE_SECONDS = 1.0
#: A script longer than this is a different product (not a short-form piece).
MAX_SCRIPT_SECONDS = 300.0
#: Rounding tolerance for tiling comparisons, in seconds (≈ 1/100 frame at 60fps).
TILE_TOLERANCE_SECONDS = 0.01


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _blank_to_none(value: object) -> object:
    if isinstance(value, str) and not value.strip():
        return None
    return value


def _finite(value: float) -> float:
    if not math.isfinite(value):
        raise ValueError("value must be a finite number")
    return value


class MotionTheme(_Strict):
    palette: PaletteKey = "midnight"
    #: Optional fontconfig family override (for example "Noto Serif CJK SC").
    font_family: str | None = Field(default=None, max_length=64)

    @field_validator("font_family", mode="before")
    @classmethod
    def _empty_family_is_none(cls, value: object) -> object:
        return _blank_to_none(value)


class TitleContent(_Strict):
    eyebrow: str | None = Field(default=None, max_length=24)
    headline: str = Field(min_length=1, max_length=44)
    subhead: str | None = Field(default=None, max_length=70)

    @field_validator("eyebrow", "subhead", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return _blank_to_none(value)


class StatementContent(_Strict):
    text: str = Field(min_length=1, max_length=140)
    #: Substrings of ``text`` painted in the accent colour. Each must actually
    #: occur in the sentence — highlighting a word that is not there would
    #: silently do nothing.
    emphasis: list[str] = Field(default_factory=list, max_length=4)
    footnote: str | None = Field(default=None, max_length=60)

    @field_validator("footnote", mode="before")
    @classmethod
    def _empty_footnote_is_none(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("emphasis")
    @classmethod
    def _emphasis_must_be_in_the_text(cls, emphasis: list[str], info) -> list[str]:
        text = info.data.get("text") or ""
        seen: list[str] = []
        for item in emphasis:
            if not item.strip():
                raise ValueError("emphasis entries must not be blank")
            if item not in text:
                raise ValueError(f"emphasis {item!r} does not occur in the statement text")
            if item in seen:
                raise ValueError(f"emphasis {item!r} is listed twice")
            seen.append(item)
        return emphasis


class StatContent(_Strict):
    value: float = Field(allow_inf_nan=False)
    prefix: str | None = Field(default=None, max_length=6)
    suffix: str | None = Field(default=None, max_length=6)
    decimals: int = Field(default=0, ge=0, le=2)
    label: str = Field(min_length=1, max_length=40)
    context: str | None = Field(default=None, max_length=70)

    @field_validator("prefix", "suffix", "context", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return _blank_to_none(value)

    @model_validator(mode="after")
    def _display_must_not_round_away_the_number(self) -> StatContent:
        if abs(round(self.value, self.decimals) - self.value) > 1e-9:
            raise ValueError(
                f"value {self.value!r} has more precision than decimals={self.decimals} can show"
            )
        return self


class BarItem(_Strict):
    label: str = Field(min_length=1, max_length=24)
    value: float = Field(gt=0, allow_inf_nan=False)


class BarsContent(_Strict):
    title: str | None = Field(default=None, max_length=40)
    items: list[BarItem] = Field(min_length=2, max_length=6)
    suffix: str | None = Field(default=None, max_length=6)
    decimals: int = Field(default=0, ge=0, le=1)
    highlight_index: int | None = Field(default=None, ge=0)

    @field_validator("title", "suffix", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return _blank_to_none(value)

    @model_validator(mode="after")
    def _bars_are_comparable(self) -> BarsContent:
        labels = [item.label for item in self.items]
        if len(set(labels)) != len(labels):
            raise ValueError("bar labels must be unique; duplicate bars cannot be told apart")
        if self.highlight_index is not None and self.highlight_index >= len(self.items):
            raise ValueError("highlight_index points past the last bar")
        for item in self.items:
            if abs(round(item.value, self.decimals) - item.value) > 1e-9:
                raise ValueError(
                    f"bar value {item.value!r} has more precision than decimals={self.decimals} shows"
                )
        return self


ListItem = Annotated[str, Field(min_length=1, max_length=44)]


class ListContent(_Strict):
    title: str | None = Field(default=None, max_length=40)
    items: list[ListItem] = Field(min_length=2, max_length=5)
    numbered: bool = True

    @field_validator("title", mode="before")
    @classmethod
    def _empty_title_is_none(cls, value: object) -> object:
        return _blank_to_none(value)


CompareItem = Annotated[str, Field(min_length=1, max_length=34)]


class CompareSide(_Strict):
    title: str = Field(min_length=1, max_length=18)
    items: list[CompareItem] = Field(min_length=1, max_length=4)


class CompareContent(_Strict):
    left: CompareSide
    right: CompareSide


class QuoteContent(_Strict):
    quote: str = Field(min_length=1, max_length=140)
    attribution: str = Field(min_length=1, max_length=36)
    role: str | None = Field(default=None, max_length=40)

    @field_validator("role", mode="before")
    @classmethod
    def _empty_role_is_none(cls, value: object) -> object:
        return _blank_to_none(value)


class StepItem(_Strict):
    title: str = Field(min_length=1, max_length=20)
    detail: str | None = Field(default=None, max_length=50)

    @field_validator("detail", mode="before")
    @classmethod
    def _empty_detail_is_none(cls, value: object) -> object:
        return _blank_to_none(value)


class StepsContent(_Strict):
    title: str | None = Field(default=None, max_length=36)
    steps: list[StepItem] = Field(min_length=2, max_length=4)

    @field_validator("title", mode="before")
    @classmethod
    def _empty_title_is_none(cls, value: object) -> object:
        return _blank_to_none(value)


class ChapterContent(_Strict):
    index: int = Field(ge=1, le=99)
    title: str = Field(min_length=1, max_length=30)
    subtitle: str | None = Field(default=None, max_length=50)

    @field_validator("subtitle", mode="before")
    @classmethod
    def _empty_subtitle_is_none(cls, value: object) -> object:
        return _blank_to_none(value)


class ImageContent(_Strict):
    image_asset_id: str = Field(min_length=1, max_length=64)
    headline: str | None = Field(default=None, max_length=44)
    caption: str | None = Field(default=None, max_length=70)
    focus: Literal["center", "top", "bottom"] = "center"

    @field_validator("headline", "caption", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return _blank_to_none(value)


class OutroContent(_Strict):
    brand: str | None = Field(default=None, max_length=20)
    headline: str = Field(min_length=1, max_length=44)
    subline: str | None = Field(default=None, max_length=70)

    @field_validator("brand", "subline", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return _blank_to_none(value)


class _SceneBase(_Strict):
    scene_id: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9_\-]*$")
    order: int = Field(ge=1, le=60)
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)
    #: How this scene is joined to the one before it. Ignored on the first scene.
    transition: TransitionKind = "dissolve"

    @field_validator("start_seconds", "end_seconds")
    @classmethod
    def _times_are_finite(cls, value: float) -> float:
        return _finite(value)

    @model_validator(mode="after")
    def _scene_has_runtime(self) -> _SceneBase:
        if self.end_seconds - self.start_seconds < MIN_SCENE_SECONDS - 1e-9:
            raise ValueError(
                f"scene {self.scene_id!r} runs {self.end_seconds - self.start_seconds:.3f}s; "
                f"a scene needs at least {MIN_SCENE_SECONDS:.1f}s to finish an entrance"
            )
        return self


class TitleScene(_SceneBase):
    template: Literal["title"] = "title"
    content: TitleContent


class StatementScene(_SceneBase):
    template: Literal["statement"] = "statement"
    content: StatementContent


class StatScene(_SceneBase):
    template: Literal["stat"] = "stat"
    content: StatContent


class BarsScene(_SceneBase):
    template: Literal["bars"] = "bars"
    content: BarsContent


class ListScene(_SceneBase):
    template: Literal["list"] = "list"
    content: ListContent


class CompareScene(_SceneBase):
    template: Literal["compare"] = "compare"
    content: CompareContent


class QuoteScene(_SceneBase):
    template: Literal["quote"] = "quote"
    content: QuoteContent


class StepsScene(_SceneBase):
    template: Literal["steps"] = "steps"
    content: StepsContent


class ChapterScene(_SceneBase):
    template: Literal["chapter"] = "chapter"
    content: ChapterContent


class ImageScene(_SceneBase):
    template: Literal["image"] = "image"
    content: ImageContent


class OutroScene(_SceneBase):
    template: Literal["outro"] = "outro"
    content: OutroContent


MotionScene = Annotated[
    TitleScene
    | StatementScene
    | StatScene
    | BarsScene
    | ListScene
    | CompareScene
    | QuoteScene
    | StepsScene
    | ChapterScene
    | ImageScene
    | OutroScene,
    Field(discriminator="template"),
]


class MotionScriptPayload(_Strict):
    version: str = "1.0"
    language: str = "zh-CN"
    title: str = Field(min_length=1, max_length=80)
    width: int = Field(ge=480, le=2160)
    height: int = Field(ge=480, le=2160)
    fps: int = Field(ge=24, le=60)
    duration_seconds: float = Field(gt=0, le=MAX_SCRIPT_SECONDS)
    theme: MotionTheme = Field(default_factory=MotionTheme)
    scenes: list[MotionScene] = Field(min_length=1, max_length=40)
    notes: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("duration_seconds")
    @classmethod
    def _duration_is_finite(cls, value: float) -> float:
        return _finite(value)

    @model_validator(mode="after")
    def _scenes_tile_the_runtime(self) -> MotionScriptPayload:
        if self.width % 2 or self.height % 2:
            raise ValueError("width and height must be even (yuv420p chroma subsampling)")
        scenes = self.scenes
        orders = [scene.order for scene in scenes]
        if orders != list(range(1, len(scenes) + 1)):
            raise ValueError("scenes must be ordered 1..n with no gaps or repeats")
        ids = [scene.scene_id for scene in scenes]
        if len(set(ids)) != len(ids):
            raise ValueError("scene_id values must be unique")
        if abs(scenes[0].start_seconds) > TILE_TOLERANCE_SECONDS:
            raise ValueError("the first scene must start at 0")
        for previous, current in itertools.pairwise(scenes):
            if abs(current.start_seconds - previous.end_seconds) > TILE_TOLERANCE_SECONDS:
                raise ValueError(
                    f"scene {previous.scene_id!r} ends at {previous.end_seconds:.3f}s but "
                    f"{current.scene_id!r} starts at {current.start_seconds:.3f}s: "
                    "scenes must tile the runtime without gaps or overlaps"
                )
        if abs(scenes[-1].end_seconds - self.duration_seconds) > TILE_TOLERANCE_SECONDS:
            raise ValueError(
                f"the last scene ends at {scenes[-1].end_seconds:.3f}s but the script runs "
                f"{self.duration_seconds:.3f}s"
            )
        return self

    def to_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json")


# --------------------------------------------------------------------------- #
# Render report — written by the endpoint after a successful render, so the
# run carries a machine-checkable record of exactly what was encoded.
# --------------------------------------------------------------------------- #


class MotionRenderOutput(_Strict):
    asset_id: str = Field(min_length=1)
    filename: str = Field(min_length=1)
    width: int = Field(ge=2)
    height: int = Field(ge=2)
    fps: int = Field(ge=1, le=120)
    duration_seconds: float = Field(gt=0)
    frame_count: int = Field(ge=1)
    codec: str = Field(min_length=1)
    pixel_format: str = Field(min_length=1)
    file_size: int = Field(ge=0)
    checksum: str = Field(min_length=1)


class MotionRenderSettings(_Strict):
    crf: int = Field(ge=0, le=51)
    preset: str = Field(min_length=1)
    palette: PaletteKey
    font_family: str = Field(min_length=1)
    grain: bool = False


class MotionRenderAudio(_Strict):
    has_audio: bool
    narration_asset_id: str | None = None
    music_asset_id: str | None = None
    bgm_volume: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _audio_flag_matches_its_inputs(self) -> MotionRenderAudio:
        supplied = bool(self.narration_asset_id or self.music_asset_id)
        if self.has_audio != supplied:
            raise ValueError("has_audio must match whether a narration or music track was supplied")
        return self


class MotionSceneRender(_Strict):
    scene_id: str = Field(min_length=1)
    template: TemplateKey
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)
    frame_count: int = Field(ge=1)


class MotionTransitionRender(_Strict):
    at_seconds: float = Field(ge=0)
    kind: TransitionKind
    duration_seconds: float = Field(gt=0)


class MotionRenderTimeline(_Strict):
    scene_count: int = Field(ge=1)
    scenes: list[MotionSceneRender] = Field(min_length=1)
    transitions: list[MotionTransitionRender] = Field(default_factory=list)

    @field_validator("scene_count")
    @classmethod
    def _scene_count_matches(cls, value: int, info) -> int:
        scenes = info.data.get("scenes") or []
        if scenes and value != len(scenes):
            raise ValueError("scene_count must equal the number of rendered scenes")
        return value

    @model_validator(mode="after")
    def _scenes_tile_the_timeline(self) -> MotionRenderTimeline:
        if abs(self.scenes[0].start_seconds) > TILE_TOLERANCE_SECONDS:
            raise ValueError("the first rendered scene must start at 0")
        for previous, current in itertools.pairwise(self.scenes):
            if abs(current.start_seconds - previous.end_seconds) > TILE_TOLERANCE_SECONDS:
                raise ValueError("rendered scenes must tile the timeline without gaps")
        return self


class MotionRenderReportPayload(_Strict):
    version: str = "1.0"
    status: Literal["rendered"] = "rendered"
    renderer: str = "local_motion_renderer"
    motion_script_artifact_id: str = Field(min_length=1)
    output: MotionRenderOutput
    settings: MotionRenderSettings
    audio: MotionRenderAudio
    timeline: MotionRenderTimeline
    notes: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _frame_counts_add_up(self) -> MotionRenderReportPayload:
        frames = sum(scene.frame_count for scene in self.timeline.scenes)
        if frames != self.output.frame_count:
            raise ValueError(
                f"scenes account for {frames} frames but the output has {self.output.frame_count}"
            )
        if self.timeline.scenes[-1].end_seconds > self.output.duration_seconds + TILE_TOLERANCE_SECONDS:
            raise ValueError("a rendered scene ends after the output video does")
        for transition in self.timeline.transitions:
            expected = round(transition.at_seconds * self.output.fps)
            if expected < 0 or expected >= self.output.frame_count:
                raise ValueError("a transition lands outside the rendered timeline")
        return self
