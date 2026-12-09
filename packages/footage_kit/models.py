from __future__ import annotations

import re
from pathlib import PurePosixPath, PureWindowsPath

from pydantic import BaseModel, Field, model_validator

#: One token normaliser for both sides of every comparison. Tags are normalised
#: at load time and queries at search time by *this* function: normalising only
#: the query let ``b-roll`` fail to match a manifest tag ``b_roll``, and let the
#: allowlist ``cc-by-4.0`` fail to match a licence written ``CC BY 4.0``. A
#: filter that silently excludes everything because of a separator is worse than
#: no filter, because the report looks like an empty library.
_TOKEN_SEPARATORS = re.compile(r"[\s_]+")


def normalize_token(value: str) -> str:
    """Fold case, underscores and whitespace into one comparable token form."""

    return _TOKEN_SEPARATORS.sub("-", value.strip().lower())


#: Licence families that require an attribution string. Kept as prefixes rather
#: than an exhaustive list so a new CC-BY port (4.0, 3.0, future) cannot slip
#: through unattributed; anything unknown is the manifest author's problem to
#: declare, and ``attribution_required`` records the answer at load time.
#: Every entry is already in :func:`normalize_token` form — ``"CC BY 4.0"``
#: arrives here as ``"cc-by-4.0"``, so the spelled-out variant needs no entry.
ATTRIBUTION_LICENCE_PREFIXES = ("cc-by",)


def attribution_required_for(license_name: str) -> bool:
    return normalize_token(license_name).startswith(ATTRIBUTION_LICENCE_PREFIXES)


class FootageEntry(BaseModel):
    """One clip in the library. Fields are the ones a licence review needs."""

    footage_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    #: Stored in normalised form (lowercase, ``_`` and whitespace folded to
    #: ``-``) so a query cannot miss a tag because of a separator. The report
    #: shows these normalised tags on purpose: they are the exact strings a
    #: reviewer must type to reproduce the search by hand.
    tags: list[str] = Field(default_factory=list)
    duration_seconds: float = Field(gt=0.0)
    aspect_ratio: str = "16:9"
    width: int | None = Field(default=None, ge=2)
    height: int | None = Field(default=None, ge=2)
    license: str = Field(min_length=1, max_length=80)
    attribution: str | None = None
    source_url: str | None = None
    language: str | None = None
    file: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_licence_and_path(self) -> FootageEntry:
        if attribution_required_for(self.license) and not (self.attribution or "").strip():
            raise ValueError(
                f"footage {self.footage_id!r} uses licence {self.license!r} "
                "and must carry an attribution string"
            )
        path = self.file.replace("\\", "/")
        if path.startswith("/") or PureWindowsPath(self.file).is_absolute():
            raise ValueError(f"footage {self.footage_id!r} must use a library-relative file path")
        parts = PurePosixPath(path).parts
        if any(part == ".." for part in parts):
            raise ValueError(f"footage {self.footage_id!r} file path must not escape the library root")
        self.tags = sorted({normalize_token(tag) for tag in self.tags if tag.strip()})
        return self

    @property
    def attribution_required(self) -> bool:
        return attribution_required_for(self.license)


class FootageLibraryManifest(BaseModel):
    version: str = "1.0"
    library_key: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=120)
    description: str = ""
    entries: list[FootageEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_unique_ids(self) -> FootageLibraryManifest:
        seen: set[str] = set()
        duplicates: set[str] = set()
        for entry in self.entries:
            if entry.footage_id in seen:
                duplicates.add(entry.footage_id)
            seen.add(entry.footage_id)
        if duplicates:
            raise ValueError(f"duplicate footage ids in manifest: {sorted(duplicates)}")
        return self


class FootageSkip(BaseModel):
    """An entry the library refused to offer, and why. Never silently dropped."""

    footage_id: str
    reason: str


class FootageMatch(BaseModel):
    footage_id: str
    title: str
    tags: list[str] = Field(default_factory=list)
    duration_seconds: float
    aspect_ratio: str
    license: str
    attribution: str | None = None
    attribution_required: bool = False
    source_url: str | None = None
    score: float
    matched_terms: list[str] = Field(default_factory=list)
    reason: str
    file: str


class FootageSearchResult(BaseModel):
    version: str = "1.0"
    library_key: str
    display_name: str
    query: str
    tags: list[str] = Field(default_factory=list)
    license_allowlist: list[str] = Field(default_factory=list)
    aspect_ratio: str | None = None
    target_duration_seconds: float | None = None
    total_entries: int = 0
    matched_entries: int = 0
    candidates: list[FootageMatch] = Field(default_factory=list)
    skipped: list[FootageSkip] = Field(default_factory=list)
    #: Entries the request filters removed (aspect ratio, licence allowlist).
    #: Separate from ``skipped`` on purpose: a filtered entry is a request that
    #: was too narrow, not a library that is broken.
    filtered_out: list[FootageSkip] = Field(default_factory=list)
    #: Entries that were compared against the query and matched none of its
    #: terms. A count, not a list: this is the "your keywords found nothing"
    #: number, and on a large library listing them all would be noise.
    unmatched_entries: int = 0
    search_status: str = "ok"
    notes: list[str] = Field(default_factory=list)
