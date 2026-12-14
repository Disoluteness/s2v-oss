from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Protocol

from packages.research_kit.models import ResearchError

TAVILY_ENDPOINT = "https://api.tavily.com/search"


class SearchProvider(Protocol):
    """What a research stage needs from a search service: query in, results out."""

    name: str

    def search(self, query: str, *, max_results: int) -> list[dict[str, Any]]: ...


class TavilySearchProvider:
    """Tavily search over plain ``urllib``.

    No SDK on purpose: this project keeps its dependency list thin, and one
    HTTPS POST does not justify a client library. The provider never raises a
    provider-specific exception — every failure becomes ``ResearchError`` with a
    reason a reviewer can act on.
    """

    name = "tavily"

    def __init__(
        self,
        api_key: str,
        *,
        endpoint: str = TAVILY_ENDPOINT,
        timeout_seconds: float = 15.0,
    ) -> None:
        if not api_key.strip():
            raise ResearchError("search provider needs an API key")
        self.api_key = api_key.strip()
        self.endpoint = endpoint
        self.timeout_seconds = timeout_seconds

    def search(self, query: str, *, max_results: int) -> list[dict[str, Any]]:
        body = json.dumps(
            {
                "api_key": self.api_key,
                "query": query,
                "max_results": max_results,
                "search_depth": "basic",
                "include_answer": False,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            self.endpoint,
            data=body,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ResearchError(f"search provider returned HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ResearchError(f"search provider is unreachable: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise ResearchError("search provider response was not JSON") from exc
        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list):
            raise ResearchError("search provider response had no results list")
        return [item for item in results if isinstance(item, dict)]
