from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path

from packages.agent_runner.models import AgentInput, AgentOutput
from packages.agent_runner.planner import SpokespersonAdPlanner
from packages.reference_kit import ReferenceVideoAnalyzer
from packages.research_kit import WebResearcher

#: Used only to pull the questions out of the user's own text. The research
#: stage does not invent follow-up questions; it reuses the ones asked.
_QUESTION_SPLIT = re.compile(r"[。！？!?\n]+")


@dataclass(frozen=True)
class ReferenceResolution:
    """Where the reference video was, or why the runner could not open it.

    The runner never receives a filesystem path from the client: a run names an
    asset id, and the runtime that owns storage resolves it. A failed
    resolution carries its own reason so the brief can state it instead of
    blaming "no reference".
    """

    path: Path | None = None
    reason: str | None = None


#: ``(run_id, asset_id) -> context manager yielding ReferenceResolution``. The
#: context owns the temporary file's lifetime; the runner only reads it.
ReferenceSource = Callable[[str, str], AbstractContextManager[ReferenceResolution]]

#: How a run says "this asset is the reference". ``role`` is what the ingest
#: stage carries through to ``source_media_review``; ``asset_type`` covers a
#: direct upload to the run. Neither is invented by the stage — an unmarked
#: asset is not promoted to reference because it happens to be a video.
REFERENCE_ROLES = frozenset({"reference", "reference_video", "mood_reference"})
REFERENCE_ASSET_TYPES = frozenset({"reference_video", "reference_clip"})

_NO_REFERENCE_REASON = (
    "the run carries no asset marked as a reference (asset role 'reference' or "
    "asset_type 'reference_video')"
)


class RuleBasedAgentRunner:
    """Stage runner for the MVP orchestration contract.

    The intake stage stays deterministic. Planning stages delegate to the
    planner, which can use an explicitly configured LLM provider with a local
    deterministic fallback. The research stage delegates to the researcher,
    which answers "disabled" rather than inventing sources when no search key
    is configured. The reference stage measures the run's reference video
    through the injected ``reference_source`` and records "not measured"
    instead of a rhythm when there is nothing to measure.
    """

    def __init__(
        self,
        *,
        planner: SpokespersonAdPlanner | None = None,
        researcher: WebResearcher | None = None,
        reference_analyzer: ReferenceVideoAnalyzer | None = None,
        reference_source: ReferenceSource | None = None,
    ) -> None:
        self.planner = planner or SpokespersonAdPlanner.from_environment()
        self.researcher = researcher or WebResearcher.from_environment()
        self.reference_analyzer = reference_analyzer or ReferenceVideoAnalyzer()
        self.reference_source = reference_source

    def run_stage(self, payload: AgentInput) -> AgentOutput:
        stage_key = payload.stage_key
        if stage_key == "intake":
            return self._intake(payload)
        if stage_key == "reference":
            return self._reference(payload)
        if stage_key == "research":
            return self._research(payload)
        if stage_key == "plan":
            return self._planner_output(self.planner.create_production_plan(self._planner_context(payload)))
        if stage_key == "script":
            return self._planner_output(self.planner.create_spoken_script(self._planner_context(payload)))
        if stage_key == "storyboard":
            return self._planner_output(self.planner.create_shot_list(self._planner_context(payload)))
        return AgentOutput(
            next_action="request_review" if payload.stage_definition.get("requires_human_review") else "write_artifact",
            artifact_type=(payload.stage_definition.get("output_artifact_types") or [None])[0],
            artifact_payload={"stage_key": stage_key, "status": "placeholder"},
            review_required=bool(payload.stage_definition.get("requires_human_review")),
            summary=f"Generated placeholder output for {stage_key}.",
        )

    def _intake(self, payload: AgentInput) -> AgentOutput:
        preferences = payload.user_preferences
        artifact = {
            "version": "1.0",
            "language": "zh-CN",
            "brand_name": preferences.get("brand_name"),
            "product_name": preferences.get("product_name"),
            "raw_script": preferences.get("raw_script", ""),
            "target_platform": preferences.get("target_platform", "douyin"),
            "aspect_ratio": preferences.get("aspect_ratio", "9:16"),
            "target_duration_seconds": preferences.get("target_duration_seconds", 15),
            "selling_points": preferences.get("selling_points", []),
            "must_keep_lines": preferences.get("must_keep_lines", []),
            "avoid_terms": preferences.get("avoid_terms", []),
        }
        return AgentOutput(
            next_action="write_artifact",
            artifact_type="intake_brief",
            artifact_payload=artifact,
            review_required=False,
            summary="Created intake brief from user input.",
        )

    def _reference(self, payload: AgentInput) -> AgentOutput:
        """Measure the run's reference video, or record that it was not measured.

        The stage cannot see the filesystem and does not accept a path from the
        client. A reference is an asset the run already ingested, marked by its
        ``role`` (or by ``asset_type`` for a direct upload), and the runtime that
        owns storage turns that id into a file for the duration of the analysis.
        Every outcome is a brief — "no reference", "not readable" and "no cuts"
        are three different answers and the run continues with the one that is
        true.
        """

        asset_id, entry, candidates = _reference_entry(payload.current_artifacts)
        label = str((entry or {}).get("label") or "").strip() or asset_id
        if not asset_id:
            brief = self.reference_analyzer.analyze(
                None,
                reason=_NO_REFERENCE_REASON,
            )
        elif self.reference_source is None:
            brief = self.reference_analyzer.analyze(
                None,
                label=label,
                reason="this runtime cannot open run assets, so the reference was not measured",
            )
        else:
            with self.reference_source(payload.run_id, asset_id) as resolved:
                brief = self.reference_analyzer.analyze(
                    resolved.path,
                    label=label,
                    reason=resolved.reason,
                )
        if candidates > 1:
            brief["notes"] = [
                *(brief.get("notes") or []),
                f"{candidates} assets are marked as references; the first one was measured",
            ]
        review_required = bool(payload.stage_definition.get("requires_human_review"))
        return AgentOutput(
            next_action="request_review" if review_required else "write_artifact",
            artifact_type="reference_video_brief",
            artifact_payload=brief,
            review_required=review_required,
            summary=_reference_summary(brief),
            risk_flags=_reference_risk_flags(brief),
        )

    def _research(self, payload: AgentInput) -> AgentOutput:
        """Collect linked sources, or record that research did not happen.

        The stage is deliberately incapable of two things: producing a source it
        did not receive, and reporting "ok" when it found nothing. Both are
        enforced again by ``research_brief.v1`` validation, so a future caller
        cannot get away with it either.
        """

        intake = payload.current_artifacts.get("intake_brief") or {}
        topic = str(intake.get("raw_script") or "").strip() or "untitled topic"
        brief = self.researcher.research(topic=topic, questions=_questions_from(topic))
        review_required = bool(payload.stage_definition.get("requires_human_review"))
        return AgentOutput(
            next_action="request_review" if review_required else "write_artifact",
            artifact_type="research_brief",
            artifact_payload=brief,
            review_required=review_required,
            summary=_research_summary(brief),
            risk_flags=_research_risk_flags(brief),
        )

    def _planner_context(self, payload: AgentInput) -> dict:
        return {
            "run_id": payload.run_id,
            "pipeline_key": payload.pipeline_key,
            "stage_key": payload.stage_key,
            "stage_definition": payload.stage_definition,
            "current_artifacts": payload.current_artifacts,
            "available_tools": payload.available_tools,
            "user_preferences": payload.user_preferences,
            "cost_policy": payload.cost_policy,
        }

    def _planner_output(self, result) -> AgentOutput:
        return AgentOutput(
            next_action="write_artifact",
            artifact_type=result.artifact_type,
            artifact_payload=result.payload,
            review_required=True,
            summary=result.summary,
            risk_flags=result.risk_flags,
        )


def _questions_from(topic: str) -> list[str]:
    """Reuse the questions already in the brief; invent none."""

    asked = [part.strip() for part in _QUESTION_SPLIT.split(topic)]
    return [part for part in asked if part and part != topic.strip()][:2]


def _research_risk_flags(brief: dict) -> list[str]:
    """One flag per way research can be missing, so a reviewer is not told "fine"."""

    return {
        "disabled": ["research_not_enabled"],
        "empty": ["research_found_nothing"],
        "failed": ["research_failed"],
    }.get(brief.get("research_status"), [])


def _reference_entry(artifacts: dict) -> tuple[str | None, dict | None, int]:
    """Find the run's reference asset in the artifacts the stage can see.

    The ingest artifacts are read in the order they become available, and the
    first marked entry wins. Returning the candidate count lets the caller say
    that a second reference was ignored instead of silently choosing one.
    """

    for artifact_type in ("source_media_review", "source_asset_manifest"):
        payload = artifacts.get(artifact_type) or {}
        entries = [
            entry
            for entry in (payload.get("source_assets") or [])
            if isinstance(entry, dict) and _is_reference_entry(entry)
        ]
        if not entries:
            continue
        first = entries[0]
        return str(first.get("asset_id") or "").strip() or None, first, len(entries)
    return None, None, 0


def _is_reference_entry(entry: dict) -> bool:
    role = str(entry.get("role") or "").strip().lower()
    asset_type = str(entry.get("asset_type") or "").strip().lower()
    return role in REFERENCE_ROLES or asset_type in REFERENCE_ASSET_TYPES


def _research_summary(brief: dict) -> str:
    status = brief.get("research_status")
    count = len(brief.get("sources") or [])
    if status == "ok":
        return f"Collected {count} linked source(s) for the topic."
    if status == "empty":
        return "Searched the topic but found no linked sources; review the questions before scripting."
    if status == "disabled":
        return "Web research is disabled; the brief lists the questions to answer by hand."
    return "Search failed; the brief records the error instead of inventing sources."


def _reference_risk_flags(brief: dict) -> list[str]:
    """One flag per way the reference can fail to guide the cut.

    ``flat`` is included: a measured reference with no cut is not a failure,
    but it does mean the cut plan gets no rhythm from it, and a reviewer who
    assumes otherwise would plan against a rhythm that was never there.
    """

    return {
        "failed": ["reference_analysis_failed"],
        "unavailable": ["reference_not_measured"],
        "flat": ["reference_has_no_cuts"],
    }.get(brief.get("reference_status"), [])


def _reference_summary(brief: dict) -> str:
    status = brief.get("reference_status")
    rhythm = brief.get("rhythm") or {}
    if status == "ok":
        return (
            f"Measured {rhythm.get('shot_count')} shot(s) in the reference: "
            f"{rhythm.get('cuts_per_minute')} hard cuts per minute ({rhythm.get('label')})."
        )
    if status == "flat":
        return (
            "The reference is one continuous shot: it constrains look, not cut rhythm."
        )
    if status == "unavailable":
        return f"No reference rhythm was measured: {brief.get('reason')}."
    return f"The reference could not be measured: {brief.get('reason')}."
