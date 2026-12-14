from datetime import UTC, datetime
from pathlib import Path

import pytest

from packages.artifact_kit import ArtifactSchemaRegistry
from packages.artifact_kit.registry import ArtifactValidationError
from packages.pipeline_kit.loader import PipelineLoader
from packages.research_kit import ResearchError, WebResearcher
from packages.tool_kit.contracts import ToolStatus
from packages.tool_kit.preflight import build_preflight_report
from packages.tool_kit.registry import ToolRegistry

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIXED_NOW = datetime(2026, 12, 14, 5, 0, 0, tzinfo=UTC)


class FakeProvider:
    """Stands in for the search API. Records what it was asked."""

    name = "tavily"

    def __init__(self, results: list[dict] | None = None, *, raises: str | None = None) -> None:
        self.results = results or []
        self.raises = raises
        self.queries: list[str] = []

    def search(self, query: str, *, max_results: int) -> list[dict]:
        self.queries.append(query)
        if self.raises:
            raise ResearchError(self.raises)
        return list(self.results)


def _researcher(provider=None, **kwargs) -> WebResearcher:
    return WebResearcher(
        provider=provider,
        now=lambda: FIXED_NOW,
        disabled_reason=kwargs.get("disabled_reason"),
    )


def _result(url: str, **overrides) -> dict:
    base = {
        "title": "Rayleigh scattering",
        "url": url,
        "content": "Shorter wavelengths scatter more in the atmosphere.",
        "published_date": "2024-03-01",
    }
    base.update(overrides)
    return base


def test_without_a_search_key_the_brief_says_disabled_not_empty() -> None:
    researcher = WebResearcher.from_environment(env={}, now=lambda: FIXED_NOW)

    brief = researcher.research(topic="为什么天空是蓝色的？", questions=["瑞利散射是什么"])

    assert brief["research_status"] == "disabled"
    assert brief["provider"] is None
    assert brief["sources"] == []
    assert brief["questions"] == ["瑞利散射是什么"]
    assert any("TAVILY_API_KEY" in note for note in brief["notes"])
    # No key is not the same as "searched and found nothing".
    assert brief["research_status"] != "empty"


def test_a_missing_key_reads_the_environment_it_is_given() -> None:
    off = WebResearcher.from_environment(env={}, now=lambda: FIXED_NOW)
    on = WebResearcher.from_environment(
        env={"TAVILY_API_KEY": "  "}, now=lambda: FIXED_NOW
    )
    assert off.provider is None
    # Whitespace is not a key either.
    assert on.provider is None


def test_linked_results_are_carried_as_returned_with_fetch_time() -> None:
    provider = FakeProvider([_result("https://example.org/a")])

    brief = _researcher(provider).research(topic="why is the sky blue")

    assert brief["research_status"] == "ok"
    assert brief["provider"] == "tavily"
    source = brief["sources"][0]
    assert source["url"] == "https://example.org/a"
    assert source["title"] == "Rayleigh scattering"
    assert source["published_at"] == "2024-03-01"
    assert source["fetched_at"] == "2026-12-14T05:00:00+00:00"


def test_results_without_an_absolute_link_are_dropped_not_repaired() -> None:
    provider = FakeProvider(
        [
            _result("ftp://example.org/file"),
            _result("/relative/path"),
            _result("https://example.org/ok"),
        ]
    )

    brief = _researcher(provider).research(topic="atmosphere")

    assert [source["url"] for source in brief["sources"]] == ["https://example.org/ok"]


def test_the_same_page_from_two_queries_is_one_source() -> None:
    provider = FakeProvider(
        [
            _result("https://example.org/a"),
            _result("https://example.org/a/#section"),
            _result("https://EXAMPLE.org/a"),
        ]
    )

    brief = _researcher(provider).research(topic="atmosphere", questions=["scattering"])

    assert len(brief["sources"]) == 1


def test_the_topic_and_follow_up_questions_become_queries() -> None:
    provider = FakeProvider([_result("https://example.org/a")])

    _researcher(provider).research(
        topic="why is the sky blue",
        questions=["what is rayleigh scattering", "why not violet", "unused third"],
    )

    # One topic query plus at most two questions: every extra query is a paid
    # provider call.
    assert provider.queries == [
        "why is the sky blue",
        "what is rayleigh scattering",
        "why not violet",
    ]


def test_sources_are_sorted_by_url_so_two_runs_agree() -> None:
    provider = FakeProvider(
        [
            _result("https://example.org/z"),
            _result("https://example.org/a"),
            _result("https://example.org/m"),
        ]
    )

    brief = _researcher(provider).research(topic="atmosphere")

    assert [source["url"] for source in brief["sources"]] == [
        "https://example.org/a",
        "https://example.org/m",
        "https://example.org/z",
    ]


def test_a_provider_error_is_reported_not_papered_over() -> None:
    brief = _researcher(FakeProvider(raises="search provider returned HTTP 401")).research(
        topic="atmosphere",
        questions=["scattering"],
    )

    assert brief["research_status"] == "failed"
    assert brief["sources"] == []
    assert any("HTTP 401" in note for note in brief["notes"])


def test_a_partial_failure_keeps_the_sources_and_records_the_failed_query() -> None:
    class FlakyProvider(FakeProvider):
        def search(self, query: str, *, max_results: int) -> list[dict]:
            self.queries.append(query)
            if query == "scattering":
                raise ResearchError("rate limited")
            return [_result("https://example.org/a")]

    brief = _researcher(FlakyProvider()).research(topic="atmosphere", questions=["scattering"])

    assert brief["research_status"] == "ok"
    assert len(brief["sources"]) == 1
    assert any("rate limited" in note for note in brief["notes"])


def test_no_results_is_empty_and_says_so() -> None:
    brief = _researcher(FakeProvider([])).research(topic="a topic nobody wrote about")

    assert brief["research_status"] == "empty"
    assert brief["sources"] == []
    assert any("no linked results" in note for note in brief["notes"])


def test_an_empty_topic_is_a_caller_error() -> None:
    with pytest.raises(ValueError, match="topic"):
        _researcher(FakeProvider([])).research(topic="   ")


def test_the_artifact_rejects_a_brief_that_claims_research_without_sources() -> None:
    registry = ArtifactSchemaRegistry()

    with pytest.raises(ArtifactValidationError, match="at least one source"):
        registry.validate(
            artifact_type="research_brief",
            payload={
                "topic": "atmosphere",
                "research_status": "ok",
                "generated_at": "2026-12-14T05:00:00+00:00",
            },
        )


def test_the_artifact_rejects_sources_under_a_disabled_status() -> None:
    registry = ArtifactSchemaRegistry()

    with pytest.raises(ArtifactValidationError, match="cannot carry sources"):
        registry.validate(
            artifact_type="research_brief",
            payload={
                "topic": "atmosphere",
                "research_status": "disabled",
                "generated_at": "2026-12-14T05:00:00+00:00",
                "sources": [
                    {
                        "title": "x",
                        "url": "https://example.org/a",
                        "fetched_at": "2026-12-14T05:00:00+00:00",
                    }
                ],
            },
        )


def test_the_artifact_rejects_a_source_that_is_not_a_link() -> None:
    registry = ArtifactSchemaRegistry()

    with pytest.raises(ArtifactValidationError, match="absolute http"):
        registry.validate(
            artifact_type="research_brief",
            payload={
                "topic": "atmosphere",
                "research_status": "ok",
                "generated_at": "2026-12-14T05:00:00+00:00",
                "sources": [
                    {
                        "title": "x",
                        "url": "example.org/a",
                        "fetched_at": "2026-12-14T05:00:00+00:00",
                    }
                ],
            },
        )


def test_a_real_brief_passes_the_artifact_contract() -> None:
    registry = ArtifactSchemaRegistry()
    brief = _researcher(FakeProvider([_result("https://example.org/a")])).research(
        topic="atmosphere"
    )

    schema = registry.validate(artifact_type="research_brief", payload=brief)

    assert schema is not None
    assert schema.schema_key == "research_brief.v1"


def test_research_is_not_placeholder_permitted() -> None:
    """A placeholder here would read as "we searched and this is the answer"."""

    registry = ArtifactSchemaRegistry()

    with pytest.raises(ArtifactValidationError):
        registry.validate(
            artifact_type="research_brief",
            payload={"stage_key": "research", "status": "placeholder"},
        )


def test_the_tool_is_unavailable_without_its_key_and_available_with_it() -> None:
    without = ToolRegistry(env={}).get_tool("tavily_web_research")
    with_key = ToolRegistry(env={"TAVILY_API_KEY": "k"}).get_tool("tavily_web_research")

    assert without is not None and with_key is not None
    assert without.capability == "web_research"
    assert without.status == ToolStatus.UNAVAILABLE
    assert without.missing_dependencies == ["env:TAVILY_API_KEY"]
    assert with_key.status == ToolStatus.AVAILABLE


def test_missing_research_degrades_the_explainer_instead_of_blocking_it() -> None:
    pipeline = PipelineLoader(PROJECT_ROOT / "pipelines").get_pipeline("animated_explainer")
    report = build_preflight_report(pipeline=pipeline, tools=ToolRegistry(env={}).discover())

    research = next(stage for stage in report["stages"] if stage["stage_key"] == "research")
    assert research["status"] == "degraded"
    assert research["degraded_capabilities"] == ["web_research"]
    assert report["blocking_issues"] == []
    assert report["overall_status"] != "blocked"


def test_the_research_stage_sits_before_the_plan_and_is_a_human_gate() -> None:
    pipeline = PipelineLoader(PROJECT_ROOT / "pipelines").get_pipeline("animated_explainer")
    stages = {stage.stage_key: stage for stage in pipeline.stages}

    assert stages["research"].order == stages["plan"].order - 1
    assert stages["research"].requires_human_review is True
    assert "research_brief" in stages["plan"].required_input_artifacts
    assert "research" in stages["plan"].depends_on_stage_keys
    # The line promises sources, not narration: research must not drag in a
    # capability this pipeline never uses.
    assert "tts" not in stages["research"].required_capabilities
