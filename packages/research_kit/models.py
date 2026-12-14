from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

#: The four answers a research stage is allowed to give. There is deliberately
#: no fifth one: a stage that cannot search must say so, and a stage that
#: searched and found nothing must say that, rather than borrowing the word
#: "ok" for both.
ResearchStatus = Literal["ok", "empty", "disabled", "failed"]


class ResearchSource(BaseModel):
    """One provider result, carried as returned rather than summarised."""

    title: str
    url: str
    snippet: str = ""
    published_at: str | None = None
    fetched_at: str
    query: str | None = None


class ResearchOutcome(BaseModel):
    topic: str
    language: str = "zh-CN"
    research_status: ResearchStatus
    provider: str | None = None
    generated_at: str
    questions: list[str] = Field(default_factory=list)
    sources: list[ResearchSource] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    def payload(self) -> dict:
        return {"version": "1.0", **self.model_dump()}


class ResearchError(RuntimeError):
    """A provider call failed; the reason is meant to reach the reviewer."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)
