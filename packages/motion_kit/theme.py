"""Colour systems and the type/spacing scale shared by every template.

Design rules this module encodes:

* **Four palettes, one structure.** Each palette is a pair of backdrop stops,
  one ink, one muted ink, one accent and a surface tone. Templates never name
  a raw colour; they ask for a role (``ink``, ``accent``, ``surface`` …), so a
  new palette is a data change, not a template change.
* **Contrast is a contract, not a taste.** Every palette is checked in tests:
  primary ink and muted ink clear WCAG AA (4.5:1) on both gradient stops, and
  ink on an accent fill clears AA too (that pairing is used by badges and
  highlighted bars).
* **Type scale in "design pixels".** Sizes are authored against a 1080-pixel
  short side and scaled linearly to the actual canvas, so a 720p and a 1080p
  render of the same script are the same picture at two resolutions.
"""

from __future__ import annotations

from dataclasses import dataclass

Color = tuple[int, int, int]

#: Design-space sizes at a 1080-pixel short side.
TYPE_SCALE: dict[str, float] = {
    "display": 216.0,
    "h1": 104.0,
    "h2": 78.0,
    "h3": 54.0,
    "body": 42.0,
    "small": 33.0,
    "label": 25.0,
    "micro": 21.0,
}

LINE_HEIGHT: dict[str, float] = {
    "display": 1.0,
    "h1": 1.16,
    "h2": 1.28,
    "h3": 1.24,
    "body": 1.42,
    "small": 1.45,
    "label": 1.3,
    "micro": 1.35,
}


@dataclass(frozen=True)
class Palette:
    key: str
    bg_top: Color
    bg_bottom: Color
    ink: Color
    ink_muted: Color
    accent: Color
    accent_ink: Color
    surface: Color
    hairline: Color
    #: Tint of the soft light leak that keeps a backdrop from looking flat.
    glow: Color


def _hex(value: str) -> Color:
    value = value.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


PALETTES: dict[str, Palette] = {
    # Default: deep navy, warm paper ink, one amber accent.
    "midnight": Palette(
        key="midnight",
        bg_top=_hex("#0A0F1E"),
        bg_bottom=_hex("#151C33"),
        ink=_hex("#F5F2EA"),
        ink_muted=_hex("#AEB6C9"),
        accent=_hex("#FFB454"),
        accent_ink=_hex("#1C1204"),
        surface=_hex("#1E2742"),
        hairline=_hex("#34405F"),
        glow=_hex("#2F5BA8"),
    ),
    # Light editorial: paper stock, black ink, vermilion accent.
    "paper": Palette(
        key="paper",
        bg_top=_hex("#F5F1E6"),
        bg_bottom=_hex("#E7E0CF"),
        ink=_hex("#14181E"),
        ink_muted=_hex("#565C66"),
        accent=_hex("#C93D0F"),
        accent_ink=_hex("#FFF6EF"),
        surface=_hex("#FCFAF4"),
        hairline=_hex("#CBC2AE"),
        glow=_hex("#D9C9A3"),
    ),
    # Cobalt: a saturated field for louder pieces; butter-yellow accent.
    "cobalt": Palette(
        key="cobalt",
        bg_top=_hex("#0E2A6B"),
        bg_bottom=_hex("#123C97"),
        ink=_hex("#F7F9FF"),
        ink_muted=_hex("#BAC8EC"),
        accent=_hex("#FFD166"),
        accent_ink=_hex("#1D1602"),
        surface=_hex("#1B3D8C"),
        hairline=_hex("#3A5BA8"),
        glow=_hex("#4C7BE0"),
    ),
    # Ember: warm dark, cream ink, coral accent — for stories with heat.
    "ember": Palette(
        key="ember",
        bg_top=_hex("#190F0C"),
        bg_bottom=_hex("#2C1913"),
        ink=_hex("#F8F0E5"),
        ink_muted=_hex("#C2AB9C"),
        accent=_hex("#FF7A45"),
        accent_ink=_hex("#1F0E06"),
        surface=_hex("#35211A"),
        hairline=_hex("#4E3327"),
        glow=_hex("#8A3A1E"),
    ),
}

DEFAULT_PALETTE = "midnight"


def resolve_palette(key: str) -> Palette:
    try:
        return PALETTES[key]
    except KeyError as exc:
        raise ValueError(f"unknown palette {key!r}") from exc


# --------------------------------------------------------------------------- #
# Contrast helpers — used by the palette test and by the renderer's own
# "is this pairing readable" guard.
# --------------------------------------------------------------------------- #


def relative_luminance(color: Color) -> float:
    def channel(value: int) -> float:
        srgb = value / 255.0
        return srgb / 12.92 if srgb <= 0.04045 else ((srgb + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(component) for component in color)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(foreground: Color, background: Color) -> float:
    lum_fg = relative_luminance(foreground)
    lum_bg = relative_luminance(background)
    lighter, darker = max(lum_fg, lum_bg), min(lum_fg, lum_bg)
    return (lighter + 0.05) / (darker + 0.05)


def mix(first: Color, second: Color, amount: float) -> Color:
    """Linear blend of two colours (``amount=0`` gives ``first``)."""

    amount = min(max(amount, 0.0), 1.0)
    return (
        round(first[0] + (second[0] - first[0]) * amount),
        round(first[1] + (second[1] - first[1]) * amount),
        round(first[2] + (second[2] - first[2]) * amount),
    )
