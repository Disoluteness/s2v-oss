"""Dated, linked sources for scripts that make claims.

Four boundaries, enforced rather than documented:

* **No invented facts.** Without a configured search provider the brief says
  ``research_status: "disabled"``; a provider error says ``"failed"``; a search
  that found nothing says ``"empty"``. None of them is dressed up as research.
* **No guessed links.** Only absolute http(s) URLs returned by the provider are
  kept. A result without one is dropped, not repaired.
* **No synthesised conclusions.** The brief carries what the provider returned
  (title, excerpt, link, dates). It does not write the claim for you, so a
  reviewer can see exactly which words came from which page.
* **No silent provider.** A failed query is recorded in ``notes`` even when the
  other queries succeeded.
"""

from packages.research_kit.models import (
    ResearchError,
    ResearchOutcome,
    ResearchSource,
    ResearchStatus,
)
from packages.research_kit.provider import SearchProvider, TavilySearchProvider
from packages.research_kit.researcher import API_KEY_ENV, WebResearcher

__all__ = [
    "API_KEY_ENV",
    "ResearchError",
    "ResearchOutcome",
    "ResearchSource",
    "ResearchStatus",
    "SearchProvider",
    "TavilySearchProvider",
    "WebResearcher",
]
