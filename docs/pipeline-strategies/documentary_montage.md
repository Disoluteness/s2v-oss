# Documentary Montage Pipeline Strategy

## Clean-Room Boundary

`documentary_montage` is implemented from scratch for Script2Video Studio. It
reuses this repository's own pipeline DSL, artifact contracts, tool contracts,
state machine, and FFmpeg workers. It does not copy OpenMontage source code,
schemas, prompts, UI code, renderer components, skills, or pipeline files.

## Product Positioning

This beta pipeline builds a footage-led piece from a **licensed archive**: search
a local footage library by keyword and tag, approve both the shots and their
credits, probe what the clips actually contain, then cut them into one montage.

It is the only line that produces a finished video with **no provider key at
all**. Search is literal and offline, the cut is FFmpeg, and everything that
would normally need a paid model — narration, music, grading — is optional and
recorded as absent when it is not there.

Primary use cases:

- Archive montage from owned or cleared footage.
- B-roll bed for a topic explainer whose narration comes from another line.
- Brand mood reel.
- Licence-cleared recap of an event.

## Stage Strategy

`intake`

- Normalize the topic, the search keywords, the target duration, the aspect
  ratio, and the licence policy for this piece.
- The licence policy belongs in the brief, not in the operator's memory: a piece
  that may only use CC0 footage should say so before the search runs.

`footage_search` — human gate

- Search the library by literal keywords and tags, import the matches into the
  run as `footage_clip` assets, and stop.
- Two questions a search cannot answer, and a human must: are these the right
  shots, and may we actually use them. Nothing downstream starts until the
  report is approved.
- Every candidate carries its `license`, `attribution`, score, and the terms
  that matched. An empty answer records why it is empty (filters, missing files,
  or no term matched) instead of a bare list.

`analysis`

- Probe the approved clips and sample frames, so the cut is based on what the
  footage contains rather than on what its title claimed.
- When an archival clip carries speech, transcription is optional and its
  absence is recorded.

`edit`

- Lay out shot order and per-shot in/out windows against the target duration.
- State plainly what is not there: no narration, no music, no grade. Describing
  a grade that will not happen is the failure mode this stage exists to prevent.

`export_clips`

- Cut the approved windows through the edit-tools `montage` operation: per
  segment `-ss`/`-t` as **input** options, then `scale` + `pad` + `setsar` +
  `fps` to one canvas, then `concat`.
- Normalisation is not cosmetic. Clips from different sources have different
  geometry and frame rate; concatenating them raw gives tearing or frozen frames
  in the second half.
- A window that starts past the end of its clip is refused. One that overruns is
  clamped to the remaining length and recorded in `montage_window_adjustments`,
  because silently delivering two seconds when three were asked for is a lie the
  reviewer cannot see.

`final_review` — human gate

- Review the cut against its own promise: the credits in the package must match
  the licences in the footage report, and the piece must not claim narration or
  music it does not have.
- Skippable when a `clip_export_manifest` exists, but the reason is recorded.

`publish`

- Package the rendered file, the access link, and the credit list the licences
  require.

## Search Scoring

The weights are published, not tuned: tag hit 8, partial tag hit 4, title hit 3,
description hit 1, whole-query title hit 6, whole-query description hit 3,
duration fit 3. Ties are broken by `footage_id`, so the same manifest and query
always produce the same order.

A duration target only breaks ties among clips that matched at least one term.
It never promotes a clip that matched nothing: "closest in length" is not
relevance, and a documentary line that hands unrelated footage to the reviewer
has already failed at its one job.

## Licence Discipline

- A manifest entry without `license` fails to load. The default is not "public
  domain".
- CC-BY entries without `attribution` fail to load. An uncreditable clip is not
  usable footage.
- A search request may carry `license_allowlist`; the report lists `licences`
  and `attribution_required_for` so the final gate can compare credits against
  licences rather than trusting memory.
- A malformed manifest degrades the library to `unavailable`. It does not take
  the API down with it: strictness belongs in the library contract, not in every
  request that happens to construct a store.

## Known Limits

- **No embedding or vector index.** Matching is literal on keywords and tags. A
  topic phrased in synonyms the manifest does not carry will return nothing —
  by design, because a thin dependency and offline operation matter more here
  than fuzzy recall.
- **No remote footage source yet.** The library is local. P6's second step (an
  optional keyed source that degrades when absent) is not wired.
- **No narration, no music.** The line does not declare `tts` or
  `avatar_video`, and the montage carries picture only: metadata says
  `montage_audio: "dropped"` with a warning, so "no audio track" is never
  confused with "silent footage".
- **No colour grading by default.** `color_grading`, `audio_processing`,
  `subtitle_generation`, and `music_generation` are optional capabilities; when
  no tool is selected the edit plan records the absence.
- Search quality is bounded by the manifest. Six synthetic samples ship with the
  repository so the line can be demonstrated; real work needs a real archive.
