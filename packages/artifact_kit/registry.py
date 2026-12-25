from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from packages.motion_kit.models import (
    MotionRenderReportPayload,
    MotionScriptPayload,
)


class ArtifactPayloadModel(BaseModel):
    model_config = ConfigDict(extra="allow")


class IntakeBriefPayload(ArtifactPayloadModel):
    version: str = "1.0"
    language: str = "zh-CN"
    raw_script: str
    target_platform: str
    aspect_ratio: str
    target_duration_seconds: int


class ProductionPlanPayload(ArtifactPayloadModel):
    version: str = "1.0"
    planner: dict[str, Any]
    title: str
    delivery: dict[str, Any]
    creative_strategy: dict[str, Any]
    tool_plan: list[dict[str, Any]]
    stage_plan: list[dict[str, Any]]
    review_checklist: list[str]


class SpokenScriptSegment(ArtifactPayloadModel):
    segment_id: str
    start_seconds: float | int
    end_seconds: float | int
    text: str
    caption: str | None = None


class SpokenScriptPayload(ArtifactPayloadModel):
    version: str = "1.0"
    planner: dict[str, Any] | None = None
    language: str = "zh-CN"
    total_duration_seconds: float | int | None = None
    segments: list[SpokenScriptSegment] = Field(min_length=1)
    full_text: str | None = None
    caption_style: dict[str, Any] | None = None


class ShotPayload(ArtifactPayloadModel):
    shot_id: str
    spoken_segment_ids: list[str] = Field(default_factory=list)
    duration_seconds: float | int | None = None


class ShotListPayload(ArtifactPayloadModel):
    version: str = "1.0"
    planner: dict[str, Any] | None = None
    aspect_ratio: str | None = None
    shots: list[ShotPayload] = Field(min_length=1)
    asset_requirements: list[dict[str, Any]] = Field(default_factory=list)
    subtitle_plan: dict[str, Any] = Field(default_factory=dict)
    music_plan: dict[str, Any] = Field(default_factory=dict)


class PreflightReportPayload(ArtifactPayloadModel):
    schema_version: str = "1.0"
    generated_at: str
    pipeline: dict[str, Any]
    overall_status: str
    summary: str | dict[str, Any]
    stages: list[dict[str, Any]]
    blocking_issues: list[dict[str, Any]] = Field(default_factory=list)
    recommendations: list[dict[str, Any]] = Field(default_factory=list)


class ExecutionPlanPayload(ArtifactPayloadModel):
    schema_version: str = "1.0"
    generated_at: str
    source: dict[str, Any]
    pipeline: dict[str, Any]
    execution_policy: str
    can_execute: bool
    summary: str
    stage_plans: list[dict[str, Any]]
    decision_log: list[dict[str, Any]]
    blocking_issues: list[dict[str, Any]] = Field(default_factory=list)
    recommendations: list[dict[str, Any]] = Field(default_factory=list)


class ProposalOptionPayload(ArtifactPayloadModel):
    option_id: str
    label: str
    status: str
    positioning: str
    tool_path: list[dict[str, Any]] = Field(default_factory=list)
    stage_plan: list[dict[str, Any]] = Field(default_factory=list)
    budget: dict[str, Any]
    estimated_timeline: dict[str, Any]
    quality_tradeoffs: list[str] = Field(default_factory=list)
    risks: list[dict[str, Any]] = Field(default_factory=list)
    style_preview: dict[str, Any]
    recommended_for: list[str] = Field(default_factory=list)


class ProposalPacketPayload(ArtifactPayloadModel):
    schema_version: str = "1.0"
    generated_at: str
    source: dict[str, Any]
    pipeline: dict[str, Any]
    run_input: dict[str, Any] = Field(default_factory=dict)
    summary: str
    recommended_option_id: str
    options: list[ProposalOptionPayload] = Field(min_length=2, max_length=3)
    budget_summary: dict[str, Any]
    timeline_summary: dict[str, Any]
    risk_summary: dict[str, Any]
    style_preview: dict[str, Any]
    approval_gate: dict[str, Any]
    next_actions: list[dict[str, Any]] = Field(default_factory=list)


class StageExecutionManifestPayload(ArtifactPayloadModel):
    schema_version: str = "1.0"
    generated_at: str
    run_id: str
    pipeline: dict[str, Any]
    source: dict[str, Any]
    summary: dict[str, Any]
    stage_tasks: list[dict[str, Any]]


class AssetManifestPayload(ArtifactPayloadModel):
    version: str = "1.0"
    assets: list[dict[str, Any]]
    reference_assets: list[dict[str, Any]] = Field(default_factory=list)


class EditPlanPayload(ArtifactPayloadModel):
    version: str = "1.0"
    timeline: list[dict[str, Any]]
    output: dict[str, Any]


class CompositionGraphPayload(ArtifactPayloadModel):
    schema_version: str = "1.0"
    generated_at: str
    source: dict[str, Any]
    render_profile: dict[str, Any] = Field(default_factory=dict)
    canvas: dict[str, Any]
    duration_seconds: float | int
    timeline: dict[str, Any]
    tracks: list[dict[str, Any]]
    layers: list[dict[str, Any]]
    captions: dict[str, Any] = Field(default_factory=dict)
    transitions: list[dict[str, Any]] = Field(default_factory=list)
    effects: list[dict[str, Any]] = Field(default_factory=list)
    audio_mix: dict[str, Any] = Field(default_factory=dict)
    render_targets: list[dict[str, Any]] = Field(default_factory=list)
    validation: dict[str, Any] = Field(default_factory=dict)


class CanvasRenderReportPayload(ArtifactPayloadModel):
    schema_version: str = "1.0"
    generated_at: str
    renderer: str
    composition_graph_artifact_id: str
    html_asset_id: str
    output: dict[str, Any]
    inputs: dict[str, Any]
    settings: dict[str, Any] = Field(default_factory=dict)
    validation: dict[str, Any] = Field(default_factory=dict)
    first_frame: dict[str, Any] = Field(default_factory=dict)


class RenderSummaryPayload(ArtifactPayloadModel):
    version: str = "1.0"
    renderer: str
    render_asset_id: str
    output: dict[str, Any]
    inputs: dict[str, Any]
    settings: dict[str, Any] = Field(default_factory=dict)


class QualityReportPayload(ArtifactPayloadModel):
    schema_version: str = "1.0"
    generated_at: str
    runner: str
    status: str
    quality_score: int
    min_score: int
    media: dict[str, Any] = Field(default_factory=dict)
    checks: list[dict[str, Any]]
    summary: dict[str, Any]
    human_review: dict[str, Any]
    commands: list[list[str]] = Field(default_factory=list)
    inputs: dict[str, Any] = Field(default_factory=dict)


class EditOperationReportPayload(ArtifactPayloadModel):
    schema_version: str = "1.0"
    generated_at: str
    operation: str
    status: str
    source_asset_ids: list[str]
    output_asset_ids: list[str]
    outputs: list[dict[str, Any]]
    settings: dict[str, Any] = Field(default_factory=dict)
    commands: list[list[str]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class PublishPackagePayload(ArtifactPayloadModel):
    version: str = "1.0"
    render_asset_id: str
    final_video_url: str | None = None
    workspace_url: str | None = None


class ReviewNotesPayload(ArtifactPayloadModel):
    version: str = "1.0"
    stage_key: str | None = None
    status: str | None = None
    notes: list[dict[str, Any]] = Field(default_factory=list)


class SourceMediaReviewPayload(ArtifactPayloadModel):
    version: str = "1.0"
    source_assets: list[dict[str, Any]] = Field(default_factory=list)
    source_links: list[dict[str, Any]] = Field(default_factory=list)
    ingest_notes: list[dict[str, Any]] = Field(default_factory=list)


class SourceAssetManifestPayload(ArtifactPayloadModel):
    version: str = "1.0"
    run_id: str
    source_assets: list[dict[str, Any]] = Field(default_factory=list)
    source_links: list[dict[str, Any]] = Field(default_factory=list)
    source_context: dict[str, Any] = Field(default_factory=dict)
    ingest_notes: list[dict[str, Any]] = Field(default_factory=list)
    analysis_entry: dict[str, Any] = Field(default_factory=dict)
    ingest_status: str = "ready"


class MediaAnalysisReportPayload(ArtifactPayloadModel):
    version: str = "1.0"
    media_summary: dict[str, Any] = Field(default_factory=dict)
    scenes: list[dict[str, Any]] = Field(default_factory=list)
    transcript: dict[str, Any] | None = None
    analysis_notes: list[dict[str, Any]] = Field(default_factory=list)


class PreRenderSignalPayload(ArtifactPayloadModel):
    """One computed promise signal (P3). ``observed`` / ``threshold`` keep the
    numbers next to the verdict so a reviewer can audit it without re-deriving."""

    signal_key: str
    severity: str  # critical | warning
    observed: dict[str, Any] = Field(default_factory=dict)
    threshold: dict[str, Any] = Field(default_factory=dict)
    message: str
    evidence: list[str] = Field(default_factory=list)


class PreRenderCheckPayload(ArtifactPayloadModel):
    """The rendered verdict of the pre-render promise gate (P3).

    Written once per composition attempt: ``status`` is ``blocked`` when the
    attempt was refused, ``confirmed_with_risk`` when a human accepted the
    critical signals, and ``pass`` when nothing critical fired.
    """

    version: str = "1.0"
    status: str  # pass | confirmed_with_risk | blocked
    motion_expectation: str = "unspecified"
    claim_declared: bool = False
    shots_total: int = 0
    signals: list[PreRenderSignalPayload] = Field(default_factory=list)
    critical_count: int = 0
    warning_count: int = 0
    accepted_quality_risk: bool = False


class VideoAnalysisBriefPayload(ArtifactPayloadModel):
    version: str = "1.0"
    run_id: str
    summary: dict[str, Any] = Field(default_factory=dict)
    source_assets: list[dict[str, Any]] = Field(default_factory=list)
    clip_planning_inputs: dict[str, Any] = Field(default_factory=dict)
    limitations: list[dict[str, Any]] = Field(default_factory=list)


class ScreeningRoomShotPayload(ArtifactPayloadModel):
    shot_id: str
    shot_number: int
    start_seconds: float | int
    end_seconds: float | int
    duration_seconds: float | int
    visual: str
    dialogue: str | None = None
    caption: str | None = None
    camera: str | None = None
    pace: str | None = None
    music: str | None = None
    sfx: str | None = None
    notes: list[str] = Field(default_factory=list)


class ScreeningRoomScenePlanPayload(ArtifactPayloadModel):
    version: str = "1.0"
    source: dict[str, Any]
    title: str
    language: str = "zh-CN"
    target_platform: str
    aspect_ratio: str
    target_duration_seconds: float | int
    theme: str | None = None
    hook: str | None = None
    overview: str | None = None
    style: str | None = None
    shots: list[ScreeningRoomShotPayload] = Field(min_length=1)
    full_dialogue: str | None = None
    caption_text: str | None = None
    parse_warnings: list[dict[str, Any]] = Field(default_factory=list)


class ClipCandidateListPayload(ArtifactPayloadModel):
    version: str = "1.0"
    candidates: list[dict[str, Any]] = Field(default_factory=list)
    selection_criteria: list[str] = Field(default_factory=list)
    review_status: str = "pending_review"


class ClipExportManifestPayload(ArtifactPayloadModel):
    version: str = "1.0"
    clips: list[dict[str, Any]] = Field(default_factory=list)
    export_status: str = "planned"
    render_profile: dict[str, Any] = Field(default_factory=dict)


class DemoFlowPlanPayload(ArtifactPayloadModel):
    version: str = "1.0"
    objective: str | None = None
    audience: str | None = None
    product_surface: dict[str, Any] = Field(default_factory=dict)
    demo_steps: list[dict[str, Any]] = Field(default_factory=list)
    prerequisites: list[dict[str, Any]] = Field(default_factory=list)
    risks: list[dict[str, Any]] = Field(default_factory=list)


class RecordingPlanPayload(ArtifactPayloadModel):
    version: str = "1.0"
    target_url: str | None = None
    viewport: dict[str, Any] = Field(default_factory=dict)
    steps: list[dict[str, Any]] = Field(default_factory=list)
    privacy_masks: list[dict[str, Any]] = Field(default_factory=list)
    capture_settings: dict[str, Any] = Field(default_factory=dict)


class ScreenCaptureManifestPayload(ArtifactPayloadModel):
    version: str = "1.0"
    captures: list[dict[str, Any]] = Field(default_factory=list)
    screenshots: list[dict[str, Any]] = Field(default_factory=list)
    capture_status: str = "planned"
    metadata: dict[str, Any] = Field(default_factory=dict)


class InteractionAnnotationPlanPayload(ArtifactPayloadModel):
    version: str = "1.0"
    annotations: list[dict[str, Any]] = Field(default_factory=list)
    callouts: list[dict[str, Any]] = Field(default_factory=list)
    cursor_plan: dict[str, Any] = Field(default_factory=dict)
    audio_cues: list[dict[str, Any]] = Field(default_factory=list)


class LocalizationPlanPayload(ArtifactPayloadModel):
    version: str = "1.0"
    target_languages: list[dict[str, Any]] = Field(default_factory=list)
    glossary: list[dict[str, Any]] = Field(default_factory=list)
    voice_casting: list[dict[str, Any]] = Field(default_factory=list)
    lip_sync_policy: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class DubbingManifestPayload(ArtifactPayloadModel):
    version: str = "1.0"
    dub_audio_tracks: list[dict[str, Any]] = Field(default_factory=list)
    subtitle_tracks: list[dict[str, Any]] = Field(default_factory=list)
    alignment_status: str = "planned"
    lip_sync_status: str = "not_requested"
    metadata: dict[str, Any] = Field(default_factory=dict)


class StoryOutlinePayload(ArtifactPayloadModel):
    version: str = "1.0"
    beats: list[dict[str, Any]] = Field(default_factory=list)
    user_asset_plan: dict[str, Any] = Field(default_factory=dict)
    supplemental_asset_plan: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ResearchSourcePayload(ArtifactPayloadModel):
    title: str
    url: str
    snippet: str = ""
    published_at: str | None = None
    fetched_at: str
    query: str | None = None


class ResearchBriefPayload(ArtifactPayloadModel):
    """The research stage's answer, including the answer "no research happened".

    The status and the sources are validated against each other: ``ok`` must
    carry at least one link, and every non-``ok`` status must carry none. A
    brief that says "researched" while listing nothing, or says "disabled"
    while listing pages, is rejected — that is the machine-checkable half of
    "do not invent facts".
    """

    version: str = "1.0"
    language: str = "zh-CN"
    topic: str = Field(min_length=1)
    research_status: Literal["ok", "empty", "disabled", "failed"]
    provider: str | None = None
    generated_at: str
    questions: list[str] = Field(default_factory=list)
    sources: list[ResearchSourcePayload] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    @field_validator("sources")
    @classmethod
    def _sources_are_absolute_links(
        cls, sources: list[ResearchSourcePayload]
    ) -> list[ResearchSourcePayload]:
        for source in sources:
            parts = urlsplit(source.url)
            if parts.scheme not in {"http", "https"} or not parts.netloc:
                raise ValueError(f"source {source.url!r} is not an absolute http(s) link")
        return sources

    @model_validator(mode="after")
    def _status_matches_sources(self) -> ResearchBriefPayload:
        if self.research_status == "ok" and not self.sources:
            raise ValueError("research_status 'ok' must carry at least one source")
        if self.research_status != "ok" and self.sources:
            raise ValueError(
                f"research_status {self.research_status!r} cannot carry sources"
            )
        return self


class ReferenceSectionPayload(ArtifactPayloadModel):
    index: int
    start_seconds: float
    end_seconds: float
    duration_seconds: float
    shot_count: int
    mean_shot_seconds: float | None = None
    split_reason: str = "whole_clip"


class ReferenceRhythmPayload(ArtifactPayloadModel):
    cut_count: int
    shot_count: int
    cuts_per_minute: float
    mean_shot_seconds: float | None = None
    median_shot_seconds: float | None = None
    shortest_shot_seconds: float | None = None
    longest_shot_seconds: float | None = None
    label: Literal["fast", "medium", "slow", "unknown"] = "unknown"
    label_rule: str = ""
    cut_density_trend: Literal["accelerating", "steady", "decelerating", "unknown"] = "unknown"


class ReferenceVisualFactsPayload(ArtifactPayloadModel):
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


class ReferenceVideoBriefPayload(ArtifactPayloadModel):
    """A reference video's structure and rhythm, or the measurement that failed.

    Validated against itself: ``ok`` must carry at least two shots and a section
    plan that tiles the duration; ``flat`` is exactly one shot in one section;
    ``unavailable`` and ``failed`` carry no measurement at all and must say why.
    A brief that claims a rhythm without the numbers behind it, or reports a
    failure with a shot plan attached, is rejected.
    """

    version: str = "1.0"
    language: str = "zh-CN"
    source_label: str | None = None
    reference_status: Literal["ok", "flat", "unavailable", "failed"]
    reason: str | None = None
    generated_at: str
    duration_seconds: float | None = None
    sections: list[ReferenceSectionPayload] = Field(default_factory=list)
    rhythm: ReferenceRhythmPayload | None = None
    visual: ReferenceVisualFactsPayload | None = None
    not_measured: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    @field_validator("sections")
    @classmethod
    def _sections_tile_the_reference(
        cls, sections: list[ReferenceSectionPayload]
    ) -> list[ReferenceSectionPayload]:
        for previous, current in itertools.pairwise(sections):
            if abs(current.start_seconds - previous.end_seconds) > 0.002:
                raise ValueError(
                    f"section {current.index} starts at {current.start_seconds}s but "
                    f"section {previous.index} ends at {previous.end_seconds}s"
                )
        return sections

    @model_validator(mode="after")
    def _status_matches_measurement(self) -> ReferenceVideoBriefPayload:
        if self.reference_status in {"unavailable", "failed"}:
            if self.sections or self.rhythm or self.visual:
                raise ValueError(
                    f"reference_status {self.reference_status!r} cannot carry a measurement"
                )
            if not (self.reason or "").strip():
                raise ValueError(
                    f"reference_status {self.reference_status!r} must say why it did not measure"
                )
            return self

        if not self.sections or self.rhythm is None or self.visual is None:
            raise ValueError(
                f"reference_status {self.reference_status!r} must carry sections, "
                "rhythm and visual facts"
            )
        if not self.duration_seconds or self.duration_seconds <= 0:
            raise ValueError("a measured brief needs a positive duration")
        if abs(self.sections[0].start_seconds) > 0.002:
            raise ValueError("the first section must start at 0s")
        if abs(self.sections[-1].end_seconds - self.duration_seconds) > 0.002:
            raise ValueError("the last section must end at the reference duration")
        shot_total = sum(section.shot_count for section in self.sections)
        if shot_total != self.rhythm.shot_count:
            raise ValueError(
                f"sections account for {shot_total} shot(s) but the rhythm reports "
                f"{self.rhythm.shot_count}"
            )
        if self.reference_status == "ok" and self.rhythm.shot_count < 2:
            raise ValueError("reference_status 'ok' must carry at least two shots")
        if self.reference_status == "flat" and (
            self.rhythm.shot_count != 1 or len(self.sections) != 1
        ):
            raise ValueError(
                "reference_status 'flat' is one continuous shot: exactly one shot "
                "and one section"
            )
        return self


class ArtifactValidationError(ValueError):
    def __init__(
        self,
        *,
        artifact_type: str,
        schema_key: str,
        errors: list[str],
    ) -> None:
        self.artifact_type = artifact_type
        self.schema_key = schema_key
        self.errors = errors
        joined = "; ".join(errors)
        super().__init__(f"{artifact_type} failed {schema_key} validation: {joined}")


@dataclass(frozen=True)
class ArtifactSchemaDefinition:
    artifact_type: str
    schema_version: str
    schema_key: str
    model: type[BaseModel]
    allow_placeholder: bool = False

    def validate(self, payload: dict[str, Any]) -> None:
        if self.allow_placeholder and _is_placeholder_payload(payload):
            return
        try:
            self.model.model_validate(payload)
        except ValidationError as exc:
            raise ArtifactValidationError(
                artifact_type=self.artifact_type,
                schema_key=self.schema_key,
                errors=_format_validation_errors(exc),
            ) from exc


class ArtifactSchemaRegistry:
    def __init__(self, schemas: list[ArtifactSchemaDefinition] | None = None) -> None:
        self._schemas: dict[tuple[str, str], ArtifactSchemaDefinition] = {}
        for schema in schemas or _default_schemas():
            self._schemas[(schema.artifact_type, schema.schema_version)] = schema

    def schema_for(
        self,
        artifact_type: str,
        schema_version: str = "1.0",
    ) -> ArtifactSchemaDefinition | None:
        return self._schemas.get((artifact_type, schema_version))

    def schema_key_for(
        self,
        artifact_type: str,
        schema_version: str = "1.0",
    ) -> str | None:
        schema = self.schema_for(artifact_type, schema_version)
        return schema.schema_key if schema else None

    def validate(
        self,
        *,
        artifact_type: str,
        payload: dict[str, Any],
        schema_version: str = "1.0",
    ) -> ArtifactSchemaDefinition | None:
        schema = self.schema_for(artifact_type, schema_version)
        if schema is None:
            return None
        schema.validate(payload)
        return schema

    def list_schemas(self) -> list[ArtifactSchemaDefinition]:
        return sorted(
            self._schemas.values(),
            key=lambda schema: (schema.artifact_type, schema.schema_version),
        )


def _default_schemas() -> list[ArtifactSchemaDefinition]:
    return [
        ArtifactSchemaDefinition("intake_brief", "1.0", "intake_brief.v1", IntakeBriefPayload),
        ArtifactSchemaDefinition(
            "production_plan",
            "1.0",
            "production_plan.v1",
            ProductionPlanPayload,
        ),
        ArtifactSchemaDefinition("spoken_script", "1.0", "spoken_script.v1", SpokenScriptPayload, allow_placeholder=True),
        ArtifactSchemaDefinition("shot_list", "1.0", "shot_list.v1", ShotListPayload, allow_placeholder=True),
        ArtifactSchemaDefinition(
            "preflight_report",
            "1.0",
            "preflight_report.v1",
            PreflightReportPayload,
        ),
        ArtifactSchemaDefinition(
            "execution_plan",
            "1.0",
            "execution_plan.v1",
            ExecutionPlanPayload,
        ),
        ArtifactSchemaDefinition(
            "proposal_packet",
            "1.0",
            "proposal_packet.v1",
            ProposalPacketPayload,
        ),
        ArtifactSchemaDefinition(
            "stage_execution_manifest",
            "1.0",
            "stage_execution_manifest.v1",
            StageExecutionManifestPayload,
        ),
        ArtifactSchemaDefinition(
            "asset_manifest",
            "1.0",
            "asset_manifest.v1",
            AssetManifestPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "edit_plan",
            "1.0",
            "edit_plan.v1",
            EditPlanPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "composition_graph",
            "1.0",
            "composition_graph.v1",
            CompositionGraphPayload,
        ),
        ArtifactSchemaDefinition(
            "canvas_render_report",
            "1.0",
            "canvas_render_report.v1",
            CanvasRenderReportPayload,
        ),
        ArtifactSchemaDefinition(
            "render_summary",
            "1.0",
            "render_summary.v1",
            RenderSummaryPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "quality_report",
            "1.0",
            "quality_report.v1",
            QualityReportPayload,
        ),
        ArtifactSchemaDefinition(
            "edit_operation_report",
            "1.0",
            "edit_operation_report.v1",
            EditOperationReportPayload,
        ),
        ArtifactSchemaDefinition(
            "publish_package",
            "1.0",
            "publish_package.v1",
            PublishPackagePayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "review_notes",
            "1.0",
            "review_notes.v1",
            ReviewNotesPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "source_media_review",
            "1.0",
            "source_media_review.v1",
            SourceMediaReviewPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "source_asset_manifest",
            "1.0",
            "source_asset_manifest.v1",
            SourceAssetManifestPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "media_analysis_report",
            "1.0",
            "media_analysis_report.v1",
            MediaAnalysisReportPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "video_analysis_brief",
            "1.0",
            "video_analysis_brief.v1",
            VideoAnalysisBriefPayload,
        ),
        ArtifactSchemaDefinition(
            "screening_room_scene_plan",
            "1.0",
            "screening_room_scene_plan.v1",
            ScreeningRoomScenePlanPayload,
        ),
        ArtifactSchemaDefinition(
            "clip_candidate_list",
            "1.0",
            "clip_candidate_list.v1",
            ClipCandidateListPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "clip_export_manifest",
            "1.0",
            "clip_export_manifest.v1",
            ClipExportManifestPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "demo_flow_plan",
            "1.0",
            "demo_flow_plan.v1",
            DemoFlowPlanPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "recording_plan",
            "1.0",
            "recording_plan.v1",
            RecordingPlanPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "screen_capture_manifest",
            "1.0",
            "screen_capture_manifest.v1",
            ScreenCaptureManifestPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "interaction_annotation_plan",
            "1.0",
            "interaction_annotation_plan.v1",
            InteractionAnnotationPlanPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "localization_plan",
            "1.0",
            "localization_plan.v1",
            LocalizationPlanPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "dubbing_manifest",
            "1.0",
            "dubbing_manifest.v1",
            DubbingManifestPayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "story_outline",
            "1.0",
            "story_outline.v1",
            StoryOutlinePayload,
            allow_placeholder=True,
        ),
        ArtifactSchemaDefinition(
            "pre_render_check",
            "1.0",
            "pre_render_check.v1",
            PreRenderCheckPayload,
            # Deliberately not placeholder-permitted: this artifact is the
            # gate's own verdict. A placeholder here would let a composition
            # bypass look like a performed check.
            allow_placeholder=False,
        ),
        ArtifactSchemaDefinition(
            "research_brief",
            "1.0",
            "research_brief.v1",
            ResearchBriefPayload,
            # Same reasoning as pre_render_check: the brief is the stage's
            # answer about whether research happened. A placeholder would let
            # "we did not search" pass as "we searched and found this".
            allow_placeholder=False,
        ),
        ArtifactSchemaDefinition(
            "reference_video_brief",
            "1.0",
            "reference_video_brief.v1",
            ReferenceVideoBriefPayload,
            # And here: "the reference has no rhythm" and "nobody measured the
            # reference" are different answers, and only a real brief can tell
            # them apart. A placeholder says neither.
            allow_placeholder=False,
        ),
        ArtifactSchemaDefinition(
            "motion_script",
            "1.0",
            "motion_script.v1",
            MotionScriptPayload,
            # A motion script is what the renderer draws; a placeholder scene
            # list would render as an empty film that still reports "rendered".
            allow_placeholder=False,
        ),
        ArtifactSchemaDefinition(
            "motion_render_report",
            "1.0",
            "motion_render_report.v1",
            MotionRenderReportPayload,
            # Same rule as pre_render_check: the report is the renderer's own
            # statement that N frames were encoded. A placeholder is a claim
            # that a video exists when none does.
            allow_placeholder=False,
        ),
    ]


def _is_placeholder_payload(payload: dict[str, Any]) -> bool:
    return payload.get("status") == "placeholder" and isinstance(payload.get("stage_key"), str)


def _format_validation_errors(exc: ValidationError) -> list[str]:
    formatted = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "<root>"
        formatted.append(f"{location}: {error['msg']}")
    return formatted
