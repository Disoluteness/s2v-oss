"""Font resolution, CJK-aware wrapping and token layout.

Nothing here guesses a font path: the family is resolved through fontconfig
(``fc-match``), the match is checked to actually be the requested family, and
the loaded face is checked to draw a CJK glyph before it is accepted. If no
face passes, the renderer refuses with an actionable message instead of
shipping a video of empty boxes.

Line breaking is CJK-aware: ideographs break anywhere, Latin runs stay whole,
and closing punctuation never starts a line while opening punctuation never
ends one.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache

from PIL import ImageFont

from packages.motion_kit.theme import TYPE_SCALE


class MotionFontError(RuntimeError):
    """No usable font for the script's language was found on this machine."""


@dataclass(frozen=True)
class FontFace:
    path: str
    index: int
    family: str


#: Families tried, in order, when the script does not pin one. Noto Sans CJK SC
#: is what the deployment image ships; the rest cover macOS / Windows hosts.
FAMILY_CANDIDATES: tuple[str, ...] = (
    "Noto Sans CJK SC",
    "Source Han Sans SC",
    "Hiragino Sans GB",
    "Heiti SC",
    "PingFang SC",
    "Microsoft YaHei",
    "WenQuanYi Zen Hei",
    "sans-serif:lang=zh-cn",
)

_REGULAR_ENV = "MOTION_FONT_REGULAR"
_BOLD_ENV = "MOTION_FONT_BOLD"

_CJK_RANGES = (
    (0x2E80, 0x2FFF),
    (0x3000, 0x303F),
    (0x3040, 0x30FF),
    (0x3400, 0x4DBF),
    (0x4E00, 0x9FFF),
    (0xF900, 0xFAFF),
    (0xFF00, 0xFFEF),
)
_OPENING = set("「『（《【“‘〈〔［｛([{")
_CLOSING = set("，。、！？；：」』）》】”’〉〕］｝…—％%,.;:!?)]}\"")


def is_cjk(char: str) -> bool:
    code = ord(char)
    return any(low <= code <= high for low, high in _CJK_RANGES)


def _check_face(path: str, index: int, family: str) -> FontFace:
    font = ImageFont.truetype(path, 32, index=index)
    mask = font.getmask("中")
    if mask.getbbox() is None:
        raise MotionFontError(f"font {path!r} cannot draw CJK ideographs")
    return FontFace(path=path, index=index, family=family)


def _from_env(variable: str, weight: str) -> FontFace | None:
    path = os.environ.get(variable, "").strip()
    if not path:
        return None
    try:
        return _check_face(path, 0, f"env:{variable}")
    except (OSError, MotionFontError) as exc:
        raise MotionFontError(
            f"{variable}={path!r} could not be loaded as the {weight} font: {exc}"
        ) from exc


def _fc_match(family: str, weight: str) -> FontFace | None:
    fc_match = shutil.which("fc-match")
    if fc_match is None:
        return None
    completed = subprocess.run(
        [
            fc_match,
            "-f",
            "%{file}|%{index}|%{family}",
            f"{family}:weight={weight}",
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if completed.returncode != 0 or not completed.stdout:
        return None
    path, _, rest = completed.stdout.partition("|")
    index_text, _, matched_families = rest.partition("|")
    if not path or not os.path.isfile(path):
        return None
    wanted = family.split(":")[0].strip().lower()
    if wanted != "sans-serif" and wanted not in matched_families.lower():
        # fontconfig handed back some unrelated fallback face.
        return None
    try:
        index = int(index_text or "0")
    except ValueError:
        index = 0
    try:
        return _check_face(path, index, family)
    except (OSError, MotionFontError):
        return None


@lru_cache(maxsize=16)
def resolve_faces(family: str | None = None) -> tuple[FontFace, FontFace]:
    """Resolve regular and bold faces for ``family`` (or the best available)."""

    regular_override = _from_env(_REGULAR_ENV, "regular")
    bold_override = _from_env(_BOLD_ENV, "bold")
    requested = [family] if family else []
    for candidate in (*requested, *FAMILY_CANDIDATES):
        regular = regular_override or _fc_match(candidate, "regular")
        bold = bold_override or _fc_match(candidate, "bold")
        if regular and bold:
            return regular, bold
    raise MotionFontError(
        "no Chinese-capable font was found. Install fonts-noto-cjk (or any "
        f"Noto Sans CJK SC), or point {_REGULAR_ENV} and {_BOLD_ENV} at .ttf/.ttc files."
    )


@lru_cache(maxsize=256)
def font_for(weight: str, size: int, family: str | None = None) -> ImageFont.FreeTypeFont:
    if weight not in {"regular", "bold"}:
        raise ValueError(f"unknown weight {weight!r}")
    regular, bold = resolve_faces(family)
    face = bold if weight == "bold" else regular
    return ImageFont.truetype(face.path, max(size, 4), index=face.index)


def type_size(role: str, unit: float) -> int:
    """Scale a role from the design scale to the actual canvas."""

    return max(8, round(TYPE_SCALE[role] * unit))


# --------------------------------------------------------------------------- #
# Tokenisation
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class TextToken:
    text: str
    start: int
    end: int
    space: bool = False


def _take_atom(text: str, index: int) -> int:
    """End index of the atom starting at ``index`` (see module docstring)."""

    length = len(text)
    cursor = index
    if text[cursor].isspace():
        while cursor < length and text[cursor].isspace():
            cursor += 1
        return cursor
    if text[cursor] in _OPENING:
        while cursor < length and text[cursor] in _OPENING:
            cursor += 1
        if cursor < length and not text[cursor].isspace():
            cursor = _take_atom(text, cursor)
        return cursor
    if is_cjk(text[cursor]):
        cursor += 1
    else:
        cursor += 1
        while cursor < length and not text[cursor].isspace() and not is_cjk(text[cursor]):
            if text[cursor] in _OPENING or text[cursor] in _CLOSING:
                break
            cursor += 1
    while cursor < length and text[cursor] in _CLOSING:
        cursor += 1
    return cursor


def tokenize(text: str) -> list[TextToken]:
    tokens: list[TextToken] = []
    index = 0
    length = len(text)
    while index < length:
        end = _take_atom(text, index)
        if end <= index:
            end = index + 1
        chunk = text[index:end]
        tokens.append(TextToken(text=chunk, start=index, end=end, space=chunk.isspace()))
        index = end
    return tokens


# --------------------------------------------------------------------------- #
# Wrapping and fitting
# --------------------------------------------------------------------------- #


def line_text(tokens: list[TextToken]) -> str:
    return "".join(token.text for token in tokens).strip()


def wrap_tokens(
    tokens: list[TextToken],
    font: ImageFont.FreeTypeFont,
    max_width: float,
) -> list[list[TextToken]]:
    space_width = font.getlength(" ")
    lines: list[list[TextToken]] = []
    current: list[TextToken] = []
    width = 0.0
    for token in tokens:
        if token.space:
            if current:
                current.append(token)
                width += space_width
            continue
        token_width = font.getlength(token.text)
        if current and width + token_width > max_width:
            while current and current[-1].space:
                current.pop()
            lines.append(current)
            current = []
            width = 0.0
        current.append(token)
        width += token_width
    if current:
        while current and current[-1].space:
            current.pop()
        lines.append(current)
    return lines


def wrap_text(text: str, font: ImageFont.FreeTypeFont, max_width: float) -> list[str]:
    return [line_text(line) for line in wrap_tokens(tokenize(text), font, max_width)]


def fit_text(
    text: str,
    *,
    weight: str,
    family: str | None,
    max_width: float,
    max_lines: int,
    start_role: str,
    unit: float,
    min_role_ratio: float = 0.62,
) -> tuple[int, ImageFont.FreeTypeFont, list[str]]:
    """Largest size in the role's range at which ``text`` fits ``max_lines``."""

    start = type_size(start_role, unit)
    floor = max(8, round(start * min_role_ratio))
    size = start
    step = max(1, round(start * 0.03))
    while True:
        font = font_for(weight, size, family)
        lines = wrap_text(text, font, max_width)
        too_many = len(lines) > max_lines
        # A single stranded glyph on the last line reads as a mistake at display
        # sizes; step down until the last line carries at least a fifth of the
        # measure (or until the floor is reached).
        orphan = len(lines) > 1 and font.getlength(lines[-1]) < max_width * 0.2
        if size <= floor or (not too_many and not orphan):
            return size, font, lines
        size = max(floor, size - step)


def text_width(text: str, font: ImageFont.FreeTypeFont, tracking: float = 0.0) -> float:
    if tracking == 0.0:
        return font.getlength(text)
    return sum(font.getlength(char) for char in text) + tracking * max(len(text) - 1, 0)


def draw_tracked(
    draw,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int, int],
    tracking: float = 0.0,
    anchor_x: str = "l",
) -> float:
    """Draw ``text`` with extra letter spacing; returns the drawn width.

    ``anchor_x`` is ``l``, ``m`` or ``r`` and refers to ``xy[0]``. The y is the
    top of the line box (Pillow's ``la``/``ma``/``ra`` anchors).
    """

    total = text_width(text, font, tracking)
    x = xy[0]
    if anchor_x == "m":
        x -= total / 2.0
    elif anchor_x == "r":
        x -= total
    if tracking == 0.0:
        draw.text((x, xy[1]), text, font=font, fill=fill, anchor="la")
        return total
    cursor = x
    for char in text:
        draw.text((cursor, xy[1]), char, font=font, fill=fill, anchor="la")
        cursor += font.getlength(char) + tracking
    return total
