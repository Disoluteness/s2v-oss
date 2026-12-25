"""Local motion-graphics engine (P8): declarative script in, rendered MP4 out.

Four boundaries this package keeps:

* **No external model.** Every frame is Pillow vector drawing over a cached
  backdrop, encoded by the FFmpeg the project already requires. A render needs
  no API key and no network.
* **A frame is a pure function.** Given the same script and the same font
  files, the same bytes come out; there is no wall clock, no ``random`` and no
  accumulated state between frames.
* **The script is not a stylesheet.** A ``motion_script`` names a template and
  the words/numbers it shows; margins, easing, colour roles and the type scale
  belong to the engine, so a script cannot describe an unreproducible layout.
* **Missing media is an error, not a shrug.** An ``image`` scene whose asset
  is not supplied fails loudly; a missing font fails with an actionable
  message instead of rendering tofu.

This package root stays importable without Pillow: the contracts in
``packages.motion_kit.models`` are used by the artifact registry and the API
models, which should not need an image library to validate data. Import
``packages.motion_kit.renderer`` (or ``templates``) when you actually render.
"""

from packages.motion_kit.easing import (
    ENTER_SECONDS,
    EXIT_SECONDS,
    ease_in_out_cubic,
    ease_out_back,
    ease_out_cubic,
    ease_out_expo,
)
from packages.motion_kit.models import (
    PALETTE_KEYS,
    TEMPLATE_KEYS,
    TRANSITION_KINDS,
    MotionRenderReportPayload,
    MotionScriptPayload,
    MotionTheme,
)
from packages.motion_kit.theme import PALETTES, Palette, contrast_ratio, resolve_palette

__all__ = [
    "ENTER_SECONDS",
    "EXIT_SECONDS",
    "PALETTES",
    "PALETTE_KEYS",
    "TEMPLATE_KEYS",
    "TRANSITION_KINDS",
    "MotionRenderReportPayload",
    "MotionScriptPayload",
    "MotionTheme",
    "Palette",
    "contrast_ratio",
    "ease_in_out_cubic",
    "ease_out_back",
    "ease_out_cubic",
    "ease_out_expo",
    "resolve_palette",
]
