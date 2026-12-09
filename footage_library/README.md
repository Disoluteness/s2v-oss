# Sample footage library

`manifest.json` is the only contract the search honours. Every entry **must** carry a
`license`; CC-BY style licences must also carry `attribution`, otherwise the library
refuses to load. That is deliberate — a montage that cannot say where a clip came from
is not worth shipping.

The six entries here are synthetic (`license: generated-sample`) and exist so that a
documentary montage can be proved end to end with **no provider keys and no network**.
The clips themselves are not committed: they are binary and reproducible.

```bash
# after cloning, once
python scripts/materialize_sample_footage.py

# regenerate everything (e.g. after editing durations in the manifest)
python scripts/materialize_sample_footage.py --force
```

## Using your own footage

Drop files under `clips/`, add matching entries to `manifest.json`, and keep the fields
honest — `license`, `attribution`, `aspect_ratio`, `duration_seconds`. The search matches
on tags, title and description **literally** (no embeddings, no fuzzy scoring), so include
the words you would actually type as a query, in every language you intend to search in.

Entries whose file is missing are not silently dropped: they come back in the search
report under `skipped` as `file_missing: ...`, so an empty result can be explained.

Point the process at a different library with `FOOTAGE_LIBRARY_ROOT=/path/to/library`.
If the manifest is absent the API still starts; search then reports
`search_status: "unavailable"` instead of pretending the library is simply empty.
