# Animation Pipeline Strategy

## Clean-Room Boundary

`animation` is implemented from scratch for Script2Video Studio. It reuses this
repository's own pipeline DSL, artifact contracts, tool contracts, state
machine, and worker abstractions, and adds a new local package
(`packages/motion_kit`) written for this project. It does not copy OpenMontage
source code, schemas, prompts, UI code, renderer components, skills, or pipeline
files. No third-party motion-graphics template, font asset, or preset is
bundled: the templates are composed in code against a system font resolved at
render time.

## Product Positioning

This beta pipeline makes a short kinetic-typography film out of the words
themselves. There is no footage to source and no model to call: the brief comes
in as a script, the storyboard is composed from that script, and the frames are
drawn and encoded locally with Pillow and FFmpeg. The result is an animated
short that works in a zero-key, offline deployment.

Primary use cases:

- Kinetic typography (a punchy statement, a launch line, a reminder).
- Stat and number callouts (one number, one sentence that explains it).
- Process and step lists.
- Quote cards and chapter cards.
- Any piece where the visual is the type, not the footage.

The line's promise is narrower than "animated video": it is *layout is the
engine's, not the script's*. A script names a template and carries words and
numbers; margins, easing, colour roles, and the type scale are decided by the
engine. That is what lets a reviewer approve text and know what will be
encoded.

## Stage Strategy

`intake`

- Normalize the language, canvas aspect ratio, target duration, and the raw
  script the film is built from. A motion-graphics film has no footage list, so
  this brief is the whole raw material.

`script`

- Turn the brief into timed narration segments.
- This is a human gate. It decides the words; everything drawn later is cut
  from the segments approved here, so a change after this point changes the
  picture, not the other way round.
- Runs on a deterministic planner when no language model is configured.

`motion_script`

- Compose the storyboard from the approved words. One template per idea, scenes
  tiling the runtime exactly, each scene at least one second long.
- Numbers are pulled from the sentence that states them, not retyped; an
  enumeration ("第一…第二…第三…") becomes one list card; a headline is never
  repeated as a body sentence; a sentence that does not fit its own card is
  merged into a longer statement card, never dropped.
- This is a human gate on *arrangement*: which template, what order, where the
  emphasis lands. The reviewer does not edit pixel coordinates because a script
  cannot carry them.

`render`

- The storyboard becomes a film here: the local renderer draws every frame and
  encodes H.264, and reports the timeline it actually encoded.
- This stage is deliberately a human gate, and equally deliberately the stage
  runner **never writes the report**. The film is produced by the
  `POST /api/runs/{run_id}/motion-render` call; until that call lands, the gate
  has nothing to show, opens with a `motion_render_report_missing` risk flag,
  and refuses to be approved (`stage_outputs_missing`).
- Once the film exists, the gate's open review request is re-scoped to the
  report and the reviewer checks legibility at phone size, transition
  restraint, timing against the report, contrast, and the audio balance.

`publish`

- Create the package: the rendered film, an access link, and the storyboard it
  was rendered from, so the file can be reproduced from storage alone.

## The Motion Script Contract (`motion_script.v1`)

A script is a closed document: `version`, `language`, `title`, `width`,
`height`, `fps`, `duration_seconds`, `theme`, `scenes`, `notes`.

- **Canvas is pinned, and even.** Width and height are even numbers between 480
  and 2160 (yuv420p chroma subsampling), fps 24–60, duration up to 300 s.
- **Scenes tile the runtime.** Scenes are ordered `1..n` with unique ids; the
  first starts at 0, each starts where the previous ended, the last ends at
  `duration_seconds`, and each runs at least 1.0 s so an entrance can finish.
  Gaps and overlaps are refused — a hole in the timeline is a frozen frame
  nobody asked for.
- **Unknown keys are refused, not ignored.** A script that tries to pin a pixel
  margin or an easing curve fails validation loudly instead of silently
  rendering the default.
- **Templates are a closed vocabulary** (11): `title`, `statement`, `stat`,
  `bars`, `list`, `compare`, `quote`, `steps`, `chapter`, `image`, `outro`.
  Each carries only the words and numbers it draws.
- **Numbers must survive their own display.** `decimals` has to round-trip the
  value, bar labels must be unique, and a highlight index must point at a bar
  that exists. Emphasis strings must actually occur in the statement they
  highlight and must not be listed twice.
- **Palettes are checked for contrast** at build time: `midnight`, `paper`,
  `cobalt`, `ember` each clear AAA for body ink and AA for muted and accent
  copy against their own surface.

## The Engine (not the script)

- **Templates compose; they do not style.** Typography, spacing, and entrance
  choreography live in `packages/motion_kit/templates.py`. Easing curves
  (`ease_out_cubic`, `ease_out_expo`, `ease_in_out_cubic`, `ease_out_back`)
  start at 0 and end at 1 and never go backwards.
- **CJK-aware text layout.** Ideographs break per character; Latin runs stay
  whole; closing punctuation never opens a line and opening punctuation never
  closes one. `fit_text` shrinks within the role's range, and avoids a stranded
  last glyph.
- **Fonts are resolved, not guessed.** `fc-match` resolves the family, the
  match is checked to actually be the requested family, and the face is checked
  to draw a CJK glyph before it is accepted; if no face passes, the render
  refuses with an actionable message instead of shipping empty boxes.
- **Determinism is a feature.** The same script, font files, and FFmpeg build
  produce the same bytes; every frame is a pure function of the script and the
  frame index.
- **Grain is a static dither, not per-frame noise.** A static noise layer is
  baked into the cached backdrop to keep dark gradients from banding; temporal
  grain is opt-in (`grain=true`), because per-frame noise turns a 10 s
  1080×1920 film from ~1 MB into ~44 MB while adding nothing a reviewer asked
  for.
- **The report measures the film, not the plan.** The renderer computes each
  scene's frame range by frame ownership, so the report's per-scene frame
  counts add up to the output frame count and its scene boundaries tile the
  encoded timeline.

## Renderer Contract (`motion_render_report.v1`)

The report is written only after an encode succeeds, and carries:

- the `rendered_video` asset id, filename, canvas, fps, duration, frame count,
  codec (`h264`), pixel format (`yuv420p`), file size, checksum;
- the encode settings that actually ran (crf, preset, palette, font family,
  grain);
- the audio facts (`has_audio`, narration asset, music asset, bgm volume) —
  `has_audio` must match what was supplied;
- the frame-measured timeline: per-scene frame counts summing to the output
  frame count, and transition positions that land inside the film.

`allow_placeholder=False`: a placeholder report would let "not rendered" pass
as "rendered".

## Review Gates

| Stage | Gate | What the reviewer decides |
| --- | --- | --- |
| `script` | human | Are these the words? |
| `motion_script` | human | Does the storyboard arrange them into one argument? |
| `render` | human | Is the cut legible, restrained, in time, readable in contrast, and balanced with its audio? |

The render gate has a hard precondition the other lines do not need: its
declared output must exist before an approval is recorded. A stage review
cannot approve a stage whose declared output artifact is missing — the render
line is the first place where the output comes from a separate call, so the
rule was made explicit in the review kernel rather than left implicit in the
runner.

## Known Limits

- No character animation, no lip-sync, no avatar. Cross-shot character
  consistency (`character_animation`) is a separate capability that depends on
  external image-to-video models and a character-bible contract; it is not
  claimed by this line.
- No automatic colour grading or footage compositing; image scenes crop and
  focus a supplied still, nothing more.
- Text is laid out, not rewritten: a sentence too long for its template is
  merged into a longer card by the composer, not summarised.
- Fonts and FFmpeg are runtime dependencies: a host without a CJK font or
  without `ffmpeg`/`ffprobe` refuses the render with a message saying what is
  missing.
- Layout is tuned for short-form legibility (phone-first), not for dense
  editorial layouts; there are no multi-column or table templates.
