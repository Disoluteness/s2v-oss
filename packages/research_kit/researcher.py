from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from dotenv import dotenv_values

from packages.research_kit.models import ResearchError, ResearchOutcome, ResearchSource
from packages.research_kit.provider import SearchProvider, TavilySearchProvider

#: Environment variable that turns research on. Absent is a normal state, not a
#: misconfiguration: most installations produce videos without claiming facts.
API_KEY_ENV = "TAVILY_API_KEY"

DEFAULT_MAX_SOURCES = 6
MAX_SOURCES = 12
#: One query for the topic plus at most two follow-up questions. Every extra
#: query is another paid provider call, and three is enough to see whether the
#: topic has dated sources at all.
MAX_QUESTIONS = 2


class WebResearcher:
    """Turn a topic into a brief of dated, linked sources — or say why it could not.

    The brief is assembled from what the provider returned. It never writes a
    claim of its own: a reviewer reads the excerpts and decides. That is why
    ``research_status`` distinguishes ``ok`` (sources found) from ``empty``
    (search ran, nothing found) from ``disabled`` (no key) from ``failed``
    (provider error).
    """

    def __init__(
        self,
        *,
        provider: SearchProvider | None = None,
        now: Callable[[], datetime] | None = None,
        disabled_reason: str | None = None,
    ) -> None:
        self.provider = provider
        self._now = now or (lambda: datetime.now(UTC))
        self.disabled_reason = disabled_reason

    @classmethod
    def from_environment(
        cls,
        *,
        env_file: Path | None = None,
        env: Mapping[str, str | None] | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> WebResearcher:
        """Build from ``TAVILY_API_KEY``; no key is a supported configuration."""

        values = dict(env) if env is not None else _load_environment(env_file)
        api_key = str(values.get(API_KEY_ENV) or "").strip()
        if not api_key:
            return cls(
                now=now,
                disabled_reason=f"{API_KEY_ENV} is not set",
            )
        return cls(provider=TavilySearchProvider(api_key), now=now)

    def research(
        self,
        *,
        topic: str,
        questions: list[str] | None = None,
        language: str = "zh-CN",
        max_sources: int = DEFAULT_MAX_SOURCES,
    ) -> dict[str, Any]:
        clean_topic = topic.strip()
        if not clean_topic:
            raise ValueError("research needs a topic")
        asked = _unique(question.strip() for question in (questions or []) if question.strip())
        queries = _unique([clean_topic, *asked[:MAX_QUESTIONS]])
        limit = max(1, min(int(max_sources), MAX_SOURCES))
        now = self._now()
        generated_at = now.isoformat()
        fetched_at = now.replace(microsecond=0).isoformat()

        if self.provider is None:
            return ResearchOutcome(
                topic=clean_topic,
                language=language,
                research_status="disabled",
                generated_at=generated_at,
                questions=asked,
                notes=[
                    "web research is disabled: "
                    + (self.disabled_reason or "no search provider is configured"),
                    (
                        "no sources were collected; the questions below are the ones to "
                        "answer by hand before scripting"
                    ),
                ],
            ).payload()

        found: dict[str, ResearchSource] = {}
        notes: list[str] = []
        failures = 0
        for query in queries:
            try:
                results = self.provider.search(query, max_results=limit)
            except ResearchError as exc:
                failures += 1
                notes.append(f"query {query!r} failed: {exc.reason}")
                continue
            for item in results:
                source = _source_from(item, query=query, fetched_at=fetched_at)
                if source is not None:
                    found.setdefault(_dedupe_key(source.url), source)

        if found:
            status = "ok"
        elif failures == len(queries):
            status = "failed"
        else:
            status = "empty"
            notes.append("the provider returned no linked results for this topic")

        sources = sorted(found.values(), key=lambda source: source.url)[:limit]
        if status == "ok" and not sources:
            # Defensive: a status that says "sources found" must carry one.
            status = "empty"
        return ResearchOutcome(
            topic=clean_topic,
            language=language,
            research_status=status,
            provider=self.provider.name,
            generated_at=generated_at,
            questions=asked,
            sources=sources,
            notes=notes,
        ).payload()


def _source_from(
    item: dict[str, Any],
    *,
    query: str,
    fetched_at: str,
) -> ResearchSource | None:
    url = str(item.get("url") or "").strip()
    if not _is_http_url(url):
        return None
    title = str(item.get("title") or "").strip() or url
    snippet = str(item.get("content") or item.get("snippet") or "").strip()
    published = item.get("published_date") or item.get("published_at")
    published_at = str(published).strip() if published else None
    return ResearchSource(
        title=title,
        url=url,
        snippet=snippet,
        published_at=published_at or None,
        fetched_at=fetched_at,
        query=query,
    )


def _is_http_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme in {"http", "https"} and bool(parts.netloc)


def _dedupe_key(url: str) -> str:
    """Same page from two queries is one source, not two votes for itself."""

    parts = urlsplit(url)
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ""))


def _unique(values) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))


def _load_environment(env_file: Path | None) -> dict[str, str | None]:
    """Same precedence as the tool registry: the shell wins over ``.env``."""

    path = env_file or Path(__file__).resolve().parents[2] / ".env"
    file_values = dotenv_values(path) if path.is_file() else {}
    return {**file_values, **os.environ}
