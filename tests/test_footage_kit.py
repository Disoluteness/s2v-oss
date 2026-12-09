import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from packages.footage_kit import FootageLibrary, FootageLibraryError
from packages.footage_kit.models import FootageEntry

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _entry(**overrides) -> dict:
    base = {
        "footage_id": "clip_one",
        "title": "Clip One",
        "description": "A calm gradient",
        "tags": ["calm", "渐变"],
        "duration_seconds": 4.0,
        "aspect_ratio": "16:9",
        "license": "generated-sample",
        "attribution": "Made locally",
        "file": "clips/clip_one.mp4",
    }
    base.update(overrides)
    return base


def _library(tmp_path: Path, entries: list[dict], *, materialize: bool = True) -> FootageLibrary:
    root = tmp_path / "library"
    (root / "clips").mkdir(parents=True, exist_ok=True)
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "library_key": "test_library",
                "display_name": "Test Library",
                "entries": entries,
            }
        ),
        encoding="utf-8",
    )
    if materialize:
        for entry in entries:
            (root / entry["file"]).parent.mkdir(parents=True, exist_ok=True)
            (root / entry["file"]).write_bytes(b"not really a video")
    return FootageLibrary.load(root)


def test_entry_without_a_licence_is_rejected() -> None:
    with pytest.raises(ValidationError):
        FootageEntry(**_entry(license=""))


def test_cc_by_entry_must_name_who_to_credit() -> None:
    with pytest.raises(ValidationError):
        FootageEntry(**_entry(license="CC-BY-4.0", attribution=""))
    allowed = FootageEntry(**_entry(license="CC-BY-4.0", attribution="Someone"))
    assert allowed.attribution_required is True


def test_file_path_cannot_escape_the_library_root() -> None:
    with pytest.raises(ValidationError):
        FootageEntry(**_entry(file="../../etc/passwd"))
    with pytest.raises(ValidationError):
        FootageEntry(**_entry(file="/absolute/path.mp4"))


def test_tags_are_normalised_to_lowercase_and_deduplicated() -> None:
    entry = FootageEntry(**_entry(tags=["Calm", "calm", " 渐变 ", ""]))
    assert entry.tags == ["calm", "渐变"]


def test_missing_files_are_reported_as_skipped(tmp_path: Path) -> None:
    library = _library(tmp_path, [_entry()], materialize=False)

    result = library.search(query="calm")

    assert result.search_status == "empty"
    assert result.candidates == []
    assert result.skipped[0].footage_id == "clip_one"
    assert "file_missing" in result.skipped[0].reason


def test_search_is_deterministic(tmp_path: Path) -> None:
    library = _library(
        tmp_path,
        [
            _entry(footage_id="a", title="Calm Water", tags=["calm"], duration_seconds=4.0),
            _entry(
                footage_id="b",
                title="Calm Sky",
                tags=["calm", "sky"],
                file="clips/clip_b.mp4",
                duration_seconds=9.0,
            ),
        ],
    )

    first = library.search(query="calm", limit=4)
    second = library.search(query="calm", limit=4)

    assert first.model_dump() == second.model_dump()
    # Identical tags and title hits tie; the tie-break is the footage id, so the
    # ranking never depends on manifest order.
    assert [match.footage_id for match in first.candidates] == ["a", "b"]


def test_chinese_keywords_match_chinese_tags(tmp_path: Path) -> None:
    library = _library(tmp_path, [_entry(tags=["渐变", "平静"])])

    result = library.search(query="渐变 平静")

    assert [match.footage_id for match in result.candidates] == ["clip_one"]
    assert "渐变" in result.candidates[0].matched_terms


def test_licence_allowlist_filters_everything_out(tmp_path: Path) -> None:
    library = _library(tmp_path, [_entry(license="generated-sample")])

    result = library.search(query="calm", license_allowlist=["CC0-1.0"])

    assert result.search_status == "empty"
    assert any("licence allowlist" in note for note in result.notes)


def test_duration_fit_reorders_equally_tagged_clips(tmp_path: Path) -> None:
    library = _library(
        tmp_path,
        [
            _entry(footage_id="short", tags=["calm"], duration_seconds=2.0, file="clips/short.mp4"),
            _entry(footage_id="long", tags=["calm"], duration_seconds=12.0, file="clips/long.mp4"),
        ],
    )

    result = library.search(query="calm", target_duration_seconds=12.0, limit=2)

    assert [match.footage_id for match in result.candidates] == ["long", "short"]
    assert result.candidates[0].score > result.candidates[1].score


def test_missing_manifest_degrades_to_unavailable(tmp_path: Path) -> None:
    library = FootageLibrary.load_optional(tmp_path / "nowhere")
    assert library.available is False

    result = library.search(query="calm")
    assert result.search_status == "unavailable"
    assert result.candidates == []

    with pytest.raises(FootageLibraryError):
        FootageLibrary.load(tmp_path / "nowhere")


def test_shipped_sample_library_loads_and_is_fully_licensed() -> None:
    library = FootageLibrary.load_optional(PROJECT_ROOT / "footage_library")
    assert library.available is True

    manifest = library.manifest
    assert manifest is not None
    assert manifest.library_key == "local_sample"
    assert manifest.entries
    assert all(entry.license for entry in manifest.entries)
    # Every sample clip says out loud that it is synthetic.
    assert {entry.license for entry in manifest.entries} == {"generated-sample"}


def test_an_unusable_manifest_degrades_instead_of_raising(tmp_path: Path) -> None:
    """The store builds this library per request, so raising here is an outage.

    A syntax error in the manifest used to propagate out of the store
    dependency and turn every endpoint that touches it into a 500. Missing and
    malformed now behave the same: an explicit "unavailable" answer.
    """

    root = tmp_path / "broken"
    root.mkdir()
    (root / "manifest.json").write_text('{"library_key": "x", "entries": [}', encoding="utf-8")

    library = FootageLibrary.load_optional(root)

    assert library.available is False
    assert "unusable" in (library.unavailable_reason or "")
    assert library.search(query="calm").search_status == "unavailable"

    # Strictness is still available where it belongs.
    with pytest.raises(FootageLibraryError):
        FootageLibrary.load(root)


def test_a_licence_mistake_degrades_instead_of_taking_the_store_down(tmp_path: Path) -> None:
    root = tmp_path / "broken"
    (root / "clips").mkdir(parents=True)
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "library_key": "broken",
                "display_name": "Broken Library",
                "entries": [_entry(license="CC-BY-4.0", attribution="")],
            }
        ),
        encoding="utf-8",
    )

    library = FootageLibrary.load_optional(root)

    # The entry is still refused — a CC-BY shot without a credit is unpublishable
    # — but the refusal is scoped to the library, not to the whole API.
    assert library.available is False
    assert "attribution" in (library.unavailable_reason or "")


def test_target_duration_does_not_promote_a_clip_that_matched_nothing(tmp_path: Path) -> None:
    library = _library(tmp_path, [_entry(tags=["calm"], duration_seconds=4.0)])

    # The duration is a perfect fit and the keywords match nothing. Duration is
    # a tie-breaker, so the answer is "nothing", not "here is a clip anyway".
    result = library.search(query="火山 喷发", target_duration_seconds=4.0)

    assert result.candidates == []
    assert result.search_status == "empty"
    assert result.matched_entries == 0
    assert result.unmatched_entries == 1
    assert any("matched none of the query terms" in note for note in result.notes)


def test_filters_record_what_they_removed_and_say_so(tmp_path: Path) -> None:
    library = _library(tmp_path, [_entry(aspect_ratio="16:9")])

    result = library.search(query="calm", aspect_ratio="9:16")

    assert result.candidates == []
    # Not "skipped": the library is fine, the request was too narrow.
    assert result.skipped == []
    assert [skip.footage_id for skip in result.filtered_out] == ["clip_one"]
    assert result.filtered_out[0].reason.startswith("aspect_ratio_filtered:")
    # The old note told the reviewer their keywords were too literal, which is a
    # different fix entirely.
    assert any("request filters" in note for note in result.notes)
    assert not any("not on meaning" in note for note in result.notes)


def test_a_licence_filter_blames_the_filter_not_the_keywords(tmp_path: Path) -> None:
    library = _library(tmp_path, [_entry(license="generated-sample")])

    result = library.search(query="calm", license_allowlist=["CC0-1.0"])

    assert result.candidates == []
    assert result.filtered_out[0].reason.startswith("license_filtered:")
    assert result.unmatched_entries == 0
    assert any("request filters" in note for note in result.notes)


def test_a_manifest_is_parsed_once_per_file_version(tmp_path: Path) -> None:
    """The store builds the library per request; parsing per request is waste.

    The cache is keyed by mtime and size, so this asserts both halves: the same
    file version reuses one parse, and an edited manifest is noticed.
    """

    library = _library(tmp_path, [_entry()])
    first = FootageLibrary.load(tmp_path / "library")
    second = FootageLibrary.load(tmp_path / "library")

    assert first.manifest is second.manifest

    manifest_path = tmp_path / "library" / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "library_key": "test_library",
                "display_name": "Test Library",
                "entries": [_entry(), _entry(footage_id="clip_two", file="clips/clip_two.mp4")],
            }
        ),
        encoding="utf-8",
    )
    reloaded = FootageLibrary.load(tmp_path / "library")

    assert reloaded.total_entries == 2
    assert reloaded.manifest is not library.manifest


def test_tags_and_licences_are_folded_the_same_way_on_both_sides(tmp_path: Path) -> None:
    """A separator in the manifest cannot make a query or a filter miss.

    ``b_roll`` used to be stored lowercase while the query side replaced
    underscores with dashes, so the tag was unreachable by its own name; the
    same asymmetry made a ``CC BY 4.0`` shot invisible to a ``cc-by-4.0``
    allowlist — and the report then blamed the keywords.
    """

    library = _library(
        tmp_path,
        [_entry(tags=["B_Roll", "calm"], license="CC BY 4.0", attribution="An archive")],
    )

    by_tag = library.search(query="b_roll")
    assert [match.footage_id for match in by_tag.candidates] == ["clip_one"]
    assert by_tag.candidates[0].matched_terms == ["b-roll"]

    by_allowlist = library.search(query="calm", license_allowlist=["cc-by-4.0"])
    assert [match.footage_id for match in by_allowlist.candidates] == ["clip_one"]
    assert by_allowlist.filtered_out == []
    # The attribution rule reads the same folded form, so a licence spelled with
    # spaces is still recognised as CC-BY.
    assert by_allowlist.candidates[0].attribution_required is True


def test_browsing_says_the_order_is_the_id(tmp_path: Path) -> None:
    library = _library(tmp_path, [_entry()])

    result = library.search(query="")

    assert [match.footage_id for match in result.candidates] == ["clip_one"]
    # Nothing was compared, so nothing may claim to have been ranked by fit.
    assert result.candidates[0].reason == "no query terms; ordered by library id"

