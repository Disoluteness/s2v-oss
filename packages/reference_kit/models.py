from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

#: Four answers, no fifth one. ``flat`` is a measurement (the reference is one
#: continuous shot as far as scene detection can see), not a failure; ``failed``
#: is reserved for measurements that could not complete.
ReferenceStatus = Literal["ok", "flat", "unavailable", "failed"]

RhythmLabel = Literal["fast", "medium", "slow", "unknown"]
CutDensityTrend = Literal["accelerating", "steady", "decelerating", "unknown"]

#: Every boundary in the brief is a hard cut found by FFmpeg's ``scene`` filter.
#: There is no transition detection and no shot-content detection here, and the
#: list travels with every brief so a reader knows where the measurement stops.
NOT_MEASURED: tuple[str, ...] = (
    "shot content and subjects",
    "camera movement",
    "transitions other than hard cuts",
    "colour, lighting and grade",
    "what the music or speech means",
)


class ReferenceSection(BaseModel):
    """A span of the reference, split where the audio pauses.

    Sections tile the whole reference: the first starts at 0, the last ends at
    the duration, and each one starts where the previous one ended. A shot
    belongs to the section its *start* falls in, so ``shot_count`` adds up to
    the reference's shot count and no shot is counted twice. A section that
    begins mid-shot therefore reports zero shots and no mean: the shot that
    runs through it started earlier.
    """

    index: int
    start_seconds: float
    end_seconds: float
    duration_seconds: float
    shot_count: int
    mean_shot_seconds: float | None = None
    split_reason: str = "whole_clip"


class ReferenceRhythm(BaseModel):
    """Cut timing, with the numbers the label was derived from.

    ``label`` is a convenience for reading, never a replacement for the
    figures: ``label_rule`` states the threshold that produced it, so a
    reviewer can disagree with the label without disputing the measurement.
    """

    cut_count: int
    shot_count: int
    cuts_per_minute: float
    mean_shot_seconds: float | None = None
    median_shot_seconds: float | None = None
    shortest_shot_seconds: float | None = None
    longest_shot_seconds: float | None = None
    label: RhythmLabel = "unknown"
    label_rule: str = ""
    cut_density_trend: CutDensityTrend = "unknown"


class ReferenceVisualFacts(BaseModel):
    """What FFmpeg measured about the picture itself."""

    width: int | None = None
    height: int | None = None
    aspect_ratio: str | None = None
    frame_rate: float | None = None
    has_audio: bool = False
    audio_dynamic_range_db: float | None = None
    silence_ratio: float | None = None
    scene_threshold: float | None = None
    detection_method: str = "ffmpeg_scene_detection"
    hard_cuts_only: bool = True


class ReferenceVideoBrief(BaseModel):
    """A reference video described as structure, rhythm and measured facts.

    The brief deliberately cannot say what a shot *shows*. It can say how many
    shots there are, how long they run, where the reference pauses, and how the
    cut density changes. ``not_measured`` names everything it is not claiming.
    """

    version: str = "1.0"
    language: str = "zh-CN"
    source_label: str | None = None
    reference_status: ReferenceStatus
    reason: str | None = None
    generated_at: str
    duration_seconds: float | None = None
    sections: list[ReferenceSection] = Field(default_factory=list)
    rhythm: ReferenceRhythm | None = None
    visual: ReferenceVisualFacts | None = None
    not_measured: list[str] = Field(default_factory=lambda: list(NOT_MEASURED))
    notes: list[str] = Field(default_factory=list)

    def payload(self) -> dict:
        return {"version": "1.0", **self.model_dump()}
