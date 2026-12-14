from __future__ import annotations

import re

from packages.agent_runner.models import AgentInput, AgentOutput
from packages.agent_runner.planner import SpokespersonAdPlanner
from packages.research_kit import WebResearcher

#: Used only to pull the questions out of the user's own text. The research
#: stage does not invent follow-up questions; it reuses the ones asked.
_QUESTION_SPLIT = re.compile(r"[。！？!?\n]+")


class RuleBasedAgentRunner:
    """Stage runner for the MVP orchestration contract.

    The intake stage stays deterministic. Planning stages delegate to the
    planner, which can use an explicitly configured LLM provider with a local
    deterministic fallback. The research stage delegates to the researcher,
    which answers "disabled" rather than inventing sources when no search key
    is configured.
    """

    def __init__(
        self,
        *,
        planner: SpokespersonAdPlanner | None = None,
        researcher: WebResearcher | None = None,
    ) -> None:
        self.planner = planner or SpokespersonAdPlanner.from_environment()
        self.researcher = researcher or WebResearcher.from_environment()

    def run_stage(self, payload: AgentInput) -> AgentOutput:
        stage_key = payload.stage_key
        if stage_key == "intake":
            return self._intake(payload)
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
