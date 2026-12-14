"""Reference video brief: structure, rhythm and measured facts, or why not.

Four boundaries the package keeps:

* It never claims what a shot *shows*. Scene detection sees a hard cut, not a
  subject, and ``not_measured`` names the rest.
* It never slices a silent reference into equal acts. Without an audio pause it
  reports one section and says so.
* A missing reference is ``unavailable``, not a failure; an unreadable one is
  ``failed``, not silence.
* The rhythm label travels with the numbers and the rule that produced it, so
  the label can be argued with without disputing the measurement.
"""

from packages.reference_kit.analyzer import (
    FAST_CUTS_PER_MINUTE,
    MAX_SECTIONS,
    MIN_SECTION_SECONDS,
    MIN_SHOT_SECONDS,
    SLOW_CUTS_PER_MINUTE,
    ReferenceVideoAnalyzer,
)
from packages.reference_kit.models import (
    NOT_MEASURED,
    CutDensityTrend,
    ReferenceRhythm,
    ReferenceSection,
    ReferenceStatus,
    ReferenceVideoBrief,
    ReferenceVisualFacts,
    RhythmLabel,
)

__all__ = [
    "FAST_CUTS_PER_MINUTE",
    "MAX_SECTIONS",
    "MIN_SECTION_SECONDS",
    "MIN_SHOT_SECONDS",
    "NOT_MEASURED",
    "SLOW_CUTS_PER_MINUTE",
    "CutDensityTrend",
    "ReferenceRhythm",
    "ReferenceSection",
    "ReferenceStatus",
    "ReferenceVideoAnalyzer",
    "ReferenceVideoBrief",
    "ReferenceVisualFacts",
    "RhythmLabel",
]
