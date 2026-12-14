from __future__ import annotations

import itertools
import statistics
from collections.abc import Callable
from datetime import UTC, datetime
from math import gcd
from pathlib import Path
from typing import Any

from packages.media_analysis_kit import AudioEnergyAnalysis, FfmpegMediaAnalyzer, SceneCut
from packages.reference_kit.models import (
    NOT_MEASURED,
    ReferenceRhythm,
    ReferenceSection,
    ReferenceStatus,
    ReferenceVideoBrief,
    ReferenceVisualFacts,
)

#: Two cuts closer together than this are the same cut as far as a brief is
#: concerned: nothing useful can be planned inside a 40 ms shot.
MIN_SHOT_SECONDS = 0.04
#: A pause shorter than this is a breath, not a section boundary.
MIN_SECTION_SECONDS = 1.0
#: More sections than this turns a reference into a shot list, which is what
#: the clip plan is for. The brief describes periods, not every beat.
MAX_SECTIONS = 4
#: Rhythm labels are thresholds over the measured cut rate, and the threshold
#: that produced the label travels with it.
FAST_CUTS_PER_MINUTE = 12.0
SLOW_CUTS_PER_MINUTE = 4.0
#: A trend needs the halves to differ by more than rounding noise.
TREND_RATIO = 1.3
MAX_CUTS = 200
#: FFmpeg's scene score is a histogram distance, so a cut between two flat
#: cards can score 0.17 (measured) while the documented example threshold is
#: 0.30. The first pass runs at the documented value; only when it finds
#: *nothing* does a second pass run lower, and the threshold that actually
#: produced the cuts is what the brief reports. Under-detecting here would
#: silently turn a cut reference into "one continuous shot".
CERTAIN_SCENE_THRESHOLD = 0.30
PROVISIONAL_SCENE_THRESHOLD = 0.10


class ReferenceVideoAnalyzer:
    """Describe a reference video as structure, rhythm and measured facts.

    The measurement reuses ``FfmpegMediaAnalyzer``: probe, scene cuts and audio
    energy. No model is called and nothing about shot *content* is inferred —
    the brief states the numbers it measured and lists what it cannot see.

    Four outcomes, no fifth: ``ok`` (at least two shots), ``flat`` (measured, no
    hard cut), ``unavailable`` (no reference supplied, or no ffmpeg), ``failed``
    (the measurement itself could not complete). A missing reference is not an
    error; a broken one is not silence.
    """

    def __init__(
        self,
        analyzer: FfmpegMediaAnalyzer | None = None,
        *,
        max_cuts: int = MAX_CUTS,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.analyzer = analyzer or FfmpegMediaAnalyzer()
        self.max_cuts = max_cuts
        self._now = now or (lambda: datetime.now(UTC))

    def analyze(
        self,
        path: Path | str | None,
        *,
        label: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        generated_at = self._now().isoformat()
        if path is None:
            return _brief(
                generated_at,
                status="unavailable",
                label=label,
                reason=reason or "no reference video was supplied",
                notes=[
                    "the run carries no reference video, so no reference structure was measured"
                ],
            )

        source = Path(path)
        if not self.analyzer.check_availability():
            return _brief(
                generated_at,
                status="unavailable",
                label=label or source.name,
                reason="ffmpeg and ffprobe are required to measure a reference video",
                notes=["ffmpeg is not installed here; the reference was not measured"],
            )
        if not source.is_file():
            return _brief(
                generated_at,
                status="failed",
                label=label or source.name,
                reason=f"reference video {source.name!r} is not readable",
                notes=["the reference asset exists in the run but not on disk"],
            )

        try:
            probe = self.analyzer.probe(source)
        except (OSError, RuntimeError, ValueError) as exc:
            return _brief(
                generated_at,
                status="failed",
                label=label or source.name,
                reason=f"ffprobe could not read the reference: {exc}",
                notes=["the reference was supplied but could not be probed"],
            )

        streams = [stream for stream in (probe.get("streams") or []) if isinstance(stream, dict)]
        video_stream = next(
            (stream for stream in streams if stream.get("codec_type") == "video"), None
        )
        audio_stream = next(
            (stream for stream in streams if stream.get("codec_type") == "audio"), None
        )
        duration_seconds = _duration(probe)
        if video_stream is None:
            return _brief(
                generated_at,
                status="failed",
                label=label or source.name,
                reason="the reference has no video stream, so it has no picture structure",
                notes=["only picture structure, rhythm and technical facts are measured"],
            )
        if duration_seconds is None or duration_seconds <= 0:
            return _brief(
                generated_at,
                status="failed",
                label=label or source.name,
                reason="the reference has no measurable duration",
                notes=["a zero-length reference cannot describe a rhythm"],
            )

        scenes = self.analyzer.detect_scene_cuts(
            source,
            duration_seconds=duration_seconds,
            threshold=CERTAIN_SCENE_THRESHOLD,
            max_cuts=self.max_cuts,
        )
        provisional = False
        if not scenes.cuts:
            # Nothing above the documented threshold. Look once more, lower:
            # flat-colour cards and low-contrast cuts score below it, and a
            # missed cut is reported as "no rhythm" — the worst kind of wrong.
            scenes = self.analyzer.detect_scene_cuts(
                source,
                duration_seconds=duration_seconds,
                threshold=PROVISIONAL_SCENE_THRESHOLD,
                max_cuts=self.max_cuts,
            )
            provisional = bool(scenes.cuts)
        cut_times = _cut_times(scenes.cuts, duration_seconds)
        audio_energy = (
            self.analyzer.analyze_audio_energy(source) if audio_stream is not None else None
        )

        shot_spans = _shot_spans(cut_times, duration_seconds)
        shot_lengths = [length for _, length in shot_spans]
        sections, pause_durations = _sections(duration_seconds, shot_spans, audio_energy)
        rhythm = _rhythm(cut_times, shot_lengths, duration_seconds)
        visual = ReferenceVisualFacts(
            width=_int_or_none(video_stream.get("width")),
            height=_int_or_none(video_stream.get("height")),
            aspect_ratio=_aspect_ratio(
                _int_or_none(video_stream.get("width")),
                _int_or_none(video_stream.get("height")),
            ),
            frame_rate=_frame_rate(video_stream),
            has_audio=audio_stream is not None,
            audio_dynamic_range_db=(
                audio_energy.dynamic_range_db if audio_energy is not None else None
            ),
            silence_ratio=audio_energy.silence_ratio if audio_energy is not None else None,
            scene_threshold=scenes.threshold,
        )

        status: ReferenceStatus = "ok" if len(shot_lengths) >= 2 else "flat"
        notes = [
            f"{len(shot_lengths)} shot(s) over {duration_seconds:.3f}s",
            (
                f"{rhythm.cut_count} hard cut(s), {rhythm.cuts_per_minute} per minute, "
                f"median shot {rhythm.median_shot_seconds}s"
            ),
        ]
        if status == "flat":
            notes.append(
                "no hard cut was detected: as far as scene detection can see, the "
                "reference is one continuous shot and offers no editing rhythm"
            )
        if provisional:
            notes.append(
                f"no cut scored above {CERTAIN_SCENE_THRESHOLD:g}; the cuts listed were "
                f"found at {PROVISIONAL_SCENE_THRESHOLD:g} — confirm them against the "
                "reference in review"
            )
        if audio_energy is None:
            notes.append("no audio track: sections are not split at pauses")
        else:
            notes.append(
                f"audio present: {len(pause_durations)} pause(s) of at least "
                f"{MIN_SECTION_SECONDS:.1f}s; silence ratio {audio_energy.silence_ratio}"
            )
        notes.extend(f"scene detection: {warning}" for warning in scenes.warnings)

        return _brief(
            generated_at,
            status=status,
            label=label or source.name,
            duration_seconds=round(duration_seconds, 3),
            sections=sections,
            rhythm=rhythm,
            visual=visual,
            notes=notes,
        )


def _brief(
    generated_at: str,
    *,
    status: ReferenceStatus,
    label: str | None = None,
    reason: str | None = None,
    duration_seconds: float | None = None,
    sections: list[ReferenceSection] | None = None,
    rhythm: ReferenceRhythm | None = None,
    visual: ReferenceVisualFacts | None = None,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    return ReferenceVideoBrief(
        source_label=label,
        reference_status=status,
        reason=reason,
        generated_at=generated_at,
        duration_seconds=duration_seconds,
        sections=sections or [],
        rhythm=rhythm,
        visual=visual,
        not_measured=list(NOT_MEASURED),
        notes=notes or [],
    ).payload()


def _cut_times(cuts: list[SceneCut], duration_seconds: float) -> list[float]:
    """Cut timestamps that can start a shot.

    A "cut" at 0 or in the last frame is the clip's own edge, not an edit; kept,
    it would invent a shot of a few milliseconds at each end.
    """

    kept = {
        round(cut.timestamp_seconds, 3)
        for cut in cuts
        if MIN_SHOT_SECONDS < cut.timestamp_seconds < duration_seconds - MIN_SHOT_SECONDS
    }
    return sorted(kept)


def _shot_spans(cut_times: list[float], duration_seconds: float) -> list[tuple[float, float]]:
    """(start, length) for every shot, in order."""

    edges = [0.0, *cut_times, round(duration_seconds, 3)]
    spans = []
    for start, end in itertools.pairwise(edges):
        length = round(end - start, 3)
        if length > 0:
            spans.append((round(start, 3), length))
    return spans


def _sections(
    duration_seconds: float,
    shot_spans: list[tuple[float, float]],
    audio_energy: AudioEnergyAnalysis | None,
) -> tuple[list[ReferenceSection], list[float]]:
    """Split the reference where the audio pauses, not at an arbitrary interval.

    A pause is the only section boundary this build can measure: it is a real
    change in the soundtrack. Without an audio track the brief says so rather
    than slicing the timeline into equal thirds and calling them acts.
    """

    pauses = (
        [
            segment
            for segment in audio_energy.segments
            if segment.kind == "silence" and segment.duration_seconds >= MIN_SECTION_SECONDS
        ]
        if audio_energy is not None
        else []
    )
    end = round(duration_seconds, 3)
    if not pauses:
        reason = "no_audio_track" if audio_energy is None else "no_audio_pause"
        return (
            [
                _section(
                    1,
                    0.0,
                    end,
                    shot_spans=shot_spans,
                    split_reason=reason,
                )
            ],
            [],
        )

    longest = sorted(pauses, key=lambda segment: segment.duration_seconds, reverse=True)
    boundaries = sorted(
        {
            round((segment.start_seconds + segment.end_seconds) / 2, 3)
            for segment in longest[: MAX_SECTIONS - 1]
        }
    )
    boundaries = [
        point for point in boundaries if MIN_SHOT_SECONDS < point < end - MIN_SHOT_SECONDS
    ]

    sections: list[ReferenceSection] = []
    start = 0.0
    for index, boundary in enumerate([*boundaries, end], start=1):
        sections.append(
            _section(
                index,
                start,
                boundary,
                shot_spans=shot_spans,
                split_reason="start" if index == 1 else "audio_pause",
            )
        )
        start = boundary
    return sections, [segment.duration_seconds for segment in longest[: len(boundaries)]]


def _section(
    index: int,
    start: float,
    end: float,
    *,
    shot_spans: list[tuple[float, float]],
    split_reason: str,
) -> ReferenceSection:
    # A shot belongs to the section its *start* falls in, which makes the
    # sections a partition: the counts add up to the reference's shot count.
    # Counting overlap instead would count a shot that straddles a pause twice
    # and break that sum.
    lengths = [length for shot_start, length in shot_spans if start <= shot_start < end]
    return ReferenceSection(
        index=index,
        start_seconds=round(start, 3),
        end_seconds=round(end, 3),
        duration_seconds=round(end - start, 3),
        shot_count=len(lengths),
        mean_shot_seconds=round(sum(lengths) / len(lengths), 3) if lengths else None,
        split_reason=split_reason,
    )


def _rhythm(
    cut_times: list[float],
    shot_lengths: list[float],
    duration_seconds: float,
) -> ReferenceRhythm:
    cut_count = len(cut_times)
    cuts_per_minute = round(cut_count / duration_seconds * 60, 3)
    label, rule = _label(cuts_per_minute)
    return ReferenceRhythm(
        cut_count=cut_count,
        shot_count=len(shot_lengths),
        cuts_per_minute=cuts_per_minute,
        mean_shot_seconds=round(sum(shot_lengths) / len(shot_lengths), 3),
        median_shot_seconds=round(statistics.median(shot_lengths), 3),
        shortest_shot_seconds=round(min(shot_lengths), 3),
        longest_shot_seconds=round(max(shot_lengths), 3),
        label=label,
        label_rule=rule,
        cut_density_trend=_trend(cut_times, duration_seconds),
    )


def _label(cuts_per_minute: float) -> tuple[str, str]:
    if cuts_per_minute > FAST_CUTS_PER_MINUTE:
        return "fast", f"> {FAST_CUTS_PER_MINUTE:g} hard cuts per minute"
    if cuts_per_minute >= SLOW_CUTS_PER_MINUTE:
        return "medium", f"{SLOW_CUTS_PER_MINUTE:g} to {FAST_CUTS_PER_MINUTE:g} hard cuts per minute"
    return "slow", f"< {SLOW_CUTS_PER_MINUTE:g} hard cuts per minute"


def _trend(cut_times: list[float], duration_seconds: float) -> str:
    """Does the reference cut faster in its second half?

    Two cuts is the minimum that can differ at all, and one cut says nothing
    about a trend — that is ``unknown``, not ``steady``.
    """

    if len(cut_times) < 2:
        return "unknown"
    midpoint = duration_seconds / 2
    first = sum(1 for timestamp in cut_times if timestamp < midpoint)
    second = len(cut_times) - first
    first_rate = first / (midpoint or 1)
    second_rate = second / ((duration_seconds - midpoint) or 1)
    if first_rate == 0:
        return "accelerating"
    if second_rate == 0:
        return "decelerating"
    ratio = second_rate / first_rate
    if ratio > TREND_RATIO:
        return "accelerating"
    if ratio < 1 / TREND_RATIO:
        return "decelerating"
    return "steady"


def _duration(probe: dict[str, Any]) -> float | None:
    candidates = [((probe.get("format") or {}).get("duration"))]
    candidates.extend(
        stream.get("duration")
        for stream in (probe.get("streams") or [])
        if isinstance(stream, dict) and stream.get("codec_type") == "video"
    )
    for value in candidates:
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            continue
        if seconds > 0:
            return seconds
    return None


def _frame_rate(video_stream: dict[str, Any]) -> float | None:
    for key in ("avg_frame_rate", "r_frame_rate"):
        raw = str(video_stream.get(key) or "")
        if "/" not in raw:
            continue
        numerator, _, denominator = raw.partition("/")
        try:
            value = float(numerator) / float(denominator)
        except (ValueError, ZeroDivisionError):
            continue
        if value > 0:
            return round(value, 3)
    return None


def _aspect_ratio(width: int | None, height: int | None) -> str | None:
    if not width or not height:
        return None
    divisor = gcd(width, height) or 1
    return f"{width // divisor}:{height // divisor}"


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
