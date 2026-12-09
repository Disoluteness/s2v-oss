"""Local footage library (P6).

The point of this package is a search that is *explainable offline*: a manifest
of clips with tags and licence fields, a keyword + tag scorer that returns the
same ordering every time, and nothing that needs a network, a model, or an API
key. That is a deliberate ceiling, not a missing feature — the project's stance
is thin dependencies and reproducible output, so a tag match that a human can
audit beats an embedding index that cannot explain itself.

What the library will not do:

* invent a licence for an entry (an entry without ``license`` fails to load);
* return results that do not exist on disk (missing files are reported as
  skipped, with the reason);
* rank by anything that cannot be recomputed from the manifest (no randomness,
  no timestamps, no model scores).
"""

from packages.footage_kit.library import FootageLibrary, FootageLibraryError
from packages.footage_kit.models import (
    FootageEntry,
    FootageLibraryManifest,
    FootageMatch,
    FootageSearchResult,
    FootageSkip,
)

__all__ = [
    "FootageEntry",
    "FootageLibrary",
    "FootageLibraryError",
    "FootageLibraryManifest",
    "FootageMatch",
    "FootageSearchResult",
    "FootageSkip",
]
