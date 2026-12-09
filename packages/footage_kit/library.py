from __future__ import annotations

import json
import os
import re
from pathlib import Path

from packages.footage_kit.models import (
    FootageEntry,
    FootageLibraryManifest,
    FootageMatch,
    FootageSearchResult,
    FootageSkip,
    normalize_token,
)

#: Query terms are split on whitespace and on the separators a Chinese query
#: tends to use. Nothing smarter on purpose: a match a reviewer cannot redo by
#: hand is not an explanation.
_TERM_SEPARATORS = re.compile(r"[\s,，、;；/|·+\-—]+")

MAX_LIMIT = 24

#: Parsed manifests, keyed by (manifest path, mtime_ns, size). The store builds
#: the library per request, so without this every HTTP call re-reads and
#: re-validates the whole manifest. The key changes whenever the file does, so
#: an edited manifest is picked up on the next request; the cache is
#: per-process and holds the last few libraries only, which is enough for the
#: one-manifest deployments this exists for.
_MANIFEST_CACHE: dict[tuple[str, int, int], tuple[FootageLibraryManifest | None, str | None]] = {}
_MANIFEST_CACHE_SIZE = 8

#: Search scoring constants. They are weights, not probabilities, and they are
#: published here so a reader can recompute any ranking by hand.
SCORE_EXACT_TAG = 8.0
SCORE_PARTIAL_TAG = 4.0
SCORE_TITLE = 3.0
SCORE_DESCRIPTION = 1.0
SCORE_WHOLE_QUERY_TITLE = 6.0
SCORE_WHOLE_QUERY_DESCRIPTION = 3.0
SCORE_DURATION_FIT = 3.0


class FootageLibraryError(ValueError):
    """The manifest exists but does not satisfy the library contract."""


def _terms(query: str) -> list[str]:
    return [term for term in (part.strip() for part in _TERM_SEPARATORS.split(query)) if term]


def _prose(value: str) -> str:
    """Lowercase free text without touching its spaces.

    Titles and descriptions are matched by substring, so folding whitespace to
    ``-`` there would break ``"calm dawn"``; only the underscore-to-dash fold is
    shared with :func:`normalize_token`.
    """

    return value.strip().lower().replace("_", "-")


def _load_manifest_cached(manifest_path: Path) -> tuple[FootageLibraryManifest | None, str | None]:
    """Parse a manifest, reusing the last parse of the same file version.

    Returns ``(manifest, None)`` or ``(None, reason)`` — never raises. Both
    outcomes are cached: a broken manifest is as worth not re-parsing on every
    request as a good one, and the stat key still changes the moment somebody
    fixes the file.
    """

    try:
        stat = manifest_path.stat()
    except OSError as exc:
        return None, f"footage library manifest at {manifest_path} is unreadable: {exc}"
    key = (str(manifest_path), stat.st_mtime_ns, stat.st_size)
    cached = _MANIFEST_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest = FootageLibraryManifest.model_validate(data)
    except (OSError, ValueError) as exc:
        # ``json.JSONDecodeError`` and pydantic's ``ValidationError`` are both
        # ``ValueError``; OSError covers a file that vanished or is unreadable.
        outcome: tuple[FootageLibraryManifest | None, str | None] = (
            None,
            f"footage library manifest at {manifest_path} is unusable: {exc}",
        )
    else:
        outcome = (manifest, None)
    if len(_MANIFEST_CACHE) >= _MANIFEST_CACHE_SIZE:
        _MANIFEST_CACHE.clear()
    _MANIFEST_CACHE[key] = outcome
    return outcome


class FootageLibrary:
    """A manifest-backed, deterministic footage search.

    ``available`` is False when the manifest itself is missing; every other
    defect (an entry whose file was never materialized, a licence allowlist that
    excludes everything) is reported per search instead of raising, because a
    run must be able to say *why* it found nothing.
    """

    def __init__(
        self,
        *,
        root: Path,
        manifest: FootageLibraryManifest | None,
        unavailable_reason: str | None = None,
    ) -> None:
        self.root = root
        self.manifest = manifest
        self.unavailable_reason = unavailable_reason

    # -- construction ----------------------------------------------------

    @classmethod
    def default_root(cls) -> Path:
        override = os.environ.get("FOOTAGE_LIBRARY_ROOT")
        if override:
            return Path(override).expanduser()
        return Path(__file__).resolve().parents[2] / "footage_library"

    @classmethod
    def load(cls, root: Path | str | None = None) -> FootageLibrary:
        """Load a manifest or raise. Used when the library is required."""

        library = cls.load_optional(root)
        if library.unavailable_reason is not None:
            raise FootageLibraryError(library.unavailable_reason)
        return library

    @classmethod
    def load_optional(cls, root: Path | str | None = None) -> FootageLibrary:
        """Load a manifest, or return an unavailable library.

        Both "there is no manifest" and "there is a manifest and it is wrong"
        land here as an explicit ``unavailable`` answer. That matters because
        the store builds this library *per request*: a typo in the manifest, or
        a CC-BY entry that forgot its attribution, would otherwise turn every
        endpoint that touches the store into a 500. Strictness lives in
        :meth:`load`, which is for callers that genuinely need the library.
        """

        resolved_root = Path(root).expanduser() if root is not None else cls.default_root()
        manifest_path = resolved_root / "manifest.json"
        if not manifest_path.is_file():
            return cls(
                root=resolved_root,
                manifest=None,
                unavailable_reason=(
                    f"footage library manifest not found at {manifest_path}; "
                    "set FOOTAGE_LIBRARY_ROOT or add footage_library/manifest.json"
                ),
            )
        manifest, reason = _load_manifest_cached(manifest_path)
        if reason is not None:
            return cls(root=resolved_root, manifest=None, unavailable_reason=reason)
        return cls(root=resolved_root, manifest=manifest)

    # -- accessors -------------------------------------------------------

    @property
    def available(self) -> bool:
        return self.manifest is not None

    @property
    def library_key(self) -> str:
        return self.manifest.library_key if self.manifest else "unavailable"

    @property
    def display_name(self) -> str:
        return self.manifest.display_name if self.manifest else "Footage library unavailable"

    @property
    def total_entries(self) -> int:
        return len(self.manifest.entries) if self.manifest else 0

    def entry(self, footage_id: str) -> FootageEntry | None:
        if self.manifest is None:
            return None
        for candidate in self.manifest.entries:
            if candidate.footage_id == footage_id:
                return candidate
        return None

    def resolve_path(self, entry: FootageEntry) -> Path:
        return (self.root / entry.file).resolve()

    def read_bytes(self, entry: FootageEntry) -> bytes:
        return self.resolve_path(entry).read_bytes()

    # -- search ----------------------------------------------------------

    def search(
        self,
        *,
        query: str = "",
        tags: list[str] | None = None,
        limit: int = 6,
        target_duration_seconds: float | None = None,
        aspect_ratio: str | None = None,
        license_allowlist: list[str] | None = None,
    ) -> FootageSearchResult:
        requested_tags = sorted({normalize_token(tag) for tag in (tags or []) if tag.strip()})
        allowlist = sorted(
            {normalize_token(name) for name in (license_allowlist or []) if name.strip()}
        )
        terms = sorted({normalize_token(term) for term in _terms(query)})
        whole_query = _prose(query)
        bounded_limit = max(1, min(int(limit), MAX_LIMIT))

        if self.manifest is None:
            return FootageSearchResult(
                library_key="unavailable",
                display_name="Footage library unavailable",
                query=query,
                tags=requested_tags,
                license_allowlist=allowlist,
                aspect_ratio=aspect_ratio,
                target_duration_seconds=target_duration_seconds,
                search_status="unavailable",
                notes=[self.unavailable_reason or "footage library is unavailable"],
            )

        candidates: list[tuple[FootageMatch, str]] = []
        skipped: list[FootageSkip] = []
        filtered_out: list[FootageSkip] = []
        unmatched = 0
        for entry in self.manifest.entries:
            # Filtered entries are recorded rather than dropped: "nothing
            # matched" and "your licence allowlist excluded everything" call for
            # completely different fixes, and a reviewer must be able to tell
            # them apart from the report alone.
            if aspect_ratio and entry.aspect_ratio != aspect_ratio:
                filtered_out.append(
                    FootageSkip(
                        footage_id=entry.footage_id,
                        reason=(
                            f"aspect_ratio_filtered: library has {entry.aspect_ratio}, "
                            f"request wants {aspect_ratio}"
                        ),
                    )
                )
                continue
            if allowlist and normalize_token(entry.license) not in allowlist:
                filtered_out.append(
                    FootageSkip(
                        footage_id=entry.footage_id,
                        reason=f"license_filtered: {entry.license} is not on the allowlist",
                    )
                )
                continue
            if not self.resolve_path(entry).is_file():
                skipped.append(
                    FootageSkip(
                        footage_id=entry.footage_id,
                        reason="file_missing: materialize the library or drop the clip in place",
                    )
                )
                continue
            score, matched_terms, reason = _score_entry(
                entry,
                terms=terms,
                requested_tags=requested_tags,
                whole_query=whole_query,
                target_duration_seconds=target_duration_seconds,
            )
            # A duration target is a tie-breaker, not a reason to show a shot.
            # Gating on the score let duration-fit alone promote an entry that
            # matched no term at all, which is how unrelated footage reached a
            # reviewer labelled "duration-fit: 1.00".
            if (terms or requested_tags) and not matched_terms:
                unmatched += 1
                continue
            candidates.append(
                (
                    FootageMatch(
                        footage_id=entry.footage_id,
                        title=entry.title,
                        tags=entry.tags,
                        duration_seconds=entry.duration_seconds,
                        aspect_ratio=entry.aspect_ratio,
                        license=entry.license,
                        attribution=entry.attribution,
                        attribution_required=entry.attribution_required,
                        source_url=entry.source_url,
                        score=score,
                        matched_terms=matched_terms,
                        reason=reason,
                        file=entry.file,
                    ),
                    entry.footage_id,
                )
            )

        candidates.sort(key=lambda item: (-item[0].score, item[1]))
        selected = [match for match, _ in candidates[:bounded_limit]]

        notes: list[str] = []
        if selected:
            # With an empty answer the single "why" line below already counts
            # these; repeating them here would print the same number twice.
            if skipped:
                notes.append(
                    f"{len(skipped)} entr{'y' if len(skipped) == 1 else 'ies'} skipped because "
                    "the clip file is missing from the library root"
                )
            if filtered_out:
                notes.append(
                    f"{len(filtered_out)} entr{'y' if len(filtered_out) == 1 else 'ies'} excluded "
                    "by the request filters (aspect ratio / licence allowlist) before any keyword "
                    "was compared"
                )
            if unmatched:
                notes.append(
                    f"{unmatched} entr{'y' if unmatched == 1 else 'ies'} compared and matched none "
                    "of the query terms"
                )
        if allowlist:
            notes.append("licence allowlist applied: " + ", ".join(allowlist))
        if not selected:
            # Say which cause actually emptied the answer. Blaming the keyword
            # matcher when a licence filter did it sends reviewers off fixing
            # their query for nothing.
            causes: list[str] = []
            if filtered_out:
                causes.append(f"{len(filtered_out)} excluded by the request filters")
            if skipped:
                causes.append(f"{len(skipped)} with a missing clip file")
            if unmatched:
                causes.append(f"{unmatched} matched none of the query terms")
            if not (terms or requested_tags):
                causes.append("no query terms were given")
            notes.append(
                "no candidate returned: " + "; ".join(causes)
                if causes
                else "no candidate returned: the library has no entries"
            )

        return FootageSearchResult(
            library_key=self.manifest.library_key,
            display_name=self.manifest.display_name,
            query=query,
            tags=requested_tags,
            license_allowlist=allowlist,
            aspect_ratio=aspect_ratio,
            target_duration_seconds=target_duration_seconds,
            total_entries=self.total_entries,
            matched_entries=len(candidates),
            candidates=selected,
            skipped=skipped,
            filtered_out=filtered_out,
            unmatched_entries=unmatched,
            search_status="ok" if selected else "empty",
            notes=notes,
        )


def _score_entry(
    entry: FootageEntry,
    *,
    terms: list[str],
    requested_tags: list[str],
    whole_query: str,
    target_duration_seconds: float | None,
) -> tuple[float, list[str], str]:
    score = 0.0
    matched: set[str] = set()
    reasons: list[str] = []
    tags = [normalize_token(tag) for tag in entry.tags]
    title = _prose(entry.title)
    description = _prose(entry.description)

    for tag in requested_tags:
        if tag in tags:
            score += SCORE_EXACT_TAG
            matched.add(tag)
            reasons.append(f"tag:{tag}")

    for term in terms:
        if term in tags:
            score += SCORE_EXACT_TAG
            matched.add(term)
            reasons.append(f"tag:{term}")
        elif any(term in tag for tag in tags):
            score += SCORE_PARTIAL_TAG
            matched.add(term)
            reasons.append(f"tag~{term}")
        elif term in title:
            score += SCORE_TITLE
            matched.add(term)
            reasons.append(f"title:{term}")
        elif term in description:
            score += SCORE_DESCRIPTION
            matched.add(term)
            reasons.append(f"description:{term}")

    if len(whole_query) >= 2:
        if whole_query in title:
            score += SCORE_WHOLE_QUERY_TITLE
            reasons.append("title:whole-query")
        elif whole_query in description:
            score += SCORE_WHOLE_QUERY_DESCRIPTION
            reasons.append("description:whole-query")

    if target_duration_seconds and target_duration_seconds > 0:
        distance = abs(entry.duration_seconds - target_duration_seconds)
        fit = max(0.0, 1.0 - distance / target_duration_seconds)
        score += SCORE_DURATION_FIT * fit
        if fit > 0:
            reasons.append(f"duration-fit:{fit:.2f}")

    if reasons:
        reason = ", ".join(reasons)
    elif target_duration_seconds:
        # No term matched and the duration is the only thing that was compared.
        reason = "no query terms; ranked by duration fit (this one fits none of it)"
    else:
        # Browsing: score is zero for everyone, so the order is the id.
        reason = "no query terms; ordered by library id"
    return round(score, 3), sorted(matched), reason
