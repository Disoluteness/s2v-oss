"""Scene templates for the motion engine.

Each template owns one visual idea: a title card, a kinetic sentence, one
number, a bar chart, a checklist, a two-sided comparison, a pull quote, a
timeline, a chapter divider, a full-bleed still, or a closing card. A template
receives only its content payload and the scene-local clock, and returns a
finished RGBA frame — it never reads the wall clock or random state.

House rules applied by every template:

* content sits inside the shared safe area and on the shared type scale;
* entrances travel a short distance (18–40 design px) and decelerate hard;
  nothing flies in from off-screen;
* elements stagger by ~80 ms, never all at once;
* after the entrance the composition holds still except for the slow glow
  drift (and counters / bars that are still resolving).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from packages.motion_kit import canvas
from packages.motion_kit.easing import (
    clamp01,
    drift,
    ease_in_out_cubic,
    ease_out_back,
    ease_out_cubic,
    ease_out_expo,
    fade_in,
    progress,
    rise,
)
from packages.motion_kit.models import (
    BarsContent,
    ChapterContent,
    CompareContent,
    ImageContent,
    ListContent,
    OutroContent,
    QuoteContent,
    StatContent,
    StatementContent,
    StepsContent,
    TitleContent,
)
from packages.motion_kit.text import (
    TextToken,
    draw_tracked,
    fit_text,
    font_for,
    line_text,
    text_width,
    tokenize,
    type_size,
    wrap_tokens,
)
from packages.motion_kit.theme import Color, Palette, mix

#: How strongly each palette's glow wash reads against its backdrop.
_GLOW_OPACITY: dict[str, float] = {
    "midnight": 0.22,
    "paper": 0.4,
    "cobalt": 0.26,
    "ember": 0.24,
}


@dataclass(frozen=True)
class SafeArea:
    left: int
    top: int
    right: int
    bottom: int


@dataclass(frozen=True)
class RenderContext:
    width: int
    height: int
    palette: Palette
    family: str | None = None
    #: asset id -> local file path for templates that embed stored media.
    assets: Mapping[str, str] = field(default_factory=dict)

    @property
    def unit(self) -> float:
        return min(self.width, self.height) / 1080.0

    @property
    def portrait(self) -> bool:
        return self.height >= self.width * 1.1

    @property
    def landscape(self) -> bool:
        return self.width >= self.height * 1.1

    @property
    def safe(self) -> SafeArea:
        width, height = self.width, self.height
        if self.portrait:
            return SafeArea(
                left=round(width * 0.086),
                top=round(height * 0.10),
                right=width - round(width * 0.086),
                bottom=round(height * 0.865),
            )
        if self.landscape:
            return SafeArea(
                left=round(width * 0.075),
                top=round(height * 0.095),
                right=width - round(width * 0.075),
                bottom=round(height * 0.885),
            )
        return SafeArea(
            left=round(width * 0.08),
            top=round(height * 0.085),
            right=width - round(width * 0.08),
            bottom=round(height * 0.88),
        )

    @property
    def content_width(self) -> int:
        safe = self.safe
        return safe.right - safe.left

    @property
    def content_height(self) -> int:
        safe = self.safe
        return safe.bottom - safe.top


class MotionAssetError(ValueError):
    """A scene names an asset the runtime was not given a path for."""


# --------------------------------------------------------------------------- #
# Shared drawing helpers
# --------------------------------------------------------------------------- #


def _u(ctx: RenderContext, value: float) -> int:
    return round(value * ctx.unit)


def _font(ctx: RenderContext, weight: str, size: int) -> ImageFont.FreeTypeFont:
    return font_for(weight, size, ctx.family)


def _frame(ctx: RenderContext, t: float, duration: float, seed: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    """Backdrop plus the slow-drifting light wash every scene shares."""

    frame = canvas.backdrop(ctx.palette.key, ctx.width, ctx.height).copy()
    phase = seed * 1.37
    drift_x = _drift_axis(t, phase) * 0.045 * ctx.width
    drift_y = _drift_axis(t + 4.0, phase) * 0.035 * ctx.height
    canvas.paint_glow(
        frame,
        ctx.palette,
        centre_x=ctx.width * 0.82 + drift_x,
        centre_y=ctx.height * 0.2 + drift_y,
        radius=ctx.width * 0.72,
        opacity=_GLOW_OPACITY.get(ctx.palette.key, 0.22),
    )
    return frame, ImageDraw.Draw(frame, "RGBA")


def _drift_axis(t: float, phase: float) -> float:
    # A slow, closed-form wander in [-1, 1]; no randomness, no state.
    return (t * (1.0 / 7.0) + phase * 0.11) % 2.0 - 1.0


def _text(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    text: str,
    font: ImageFont.FreeTypeFont,
    color: Color,
    opacity: float,
    *,
    anchor_x: str = "l",
    tracking: float = 0.0,
) -> None:
    if opacity <= 0.004 or not text:
        return
    draw_tracked(draw, (x, y), text, font, canvas.rgba(color, opacity), tracking=tracking, anchor_x=anchor_x)


def _labeled_eyebrow(
    draw: ImageDraw.ImageDraw,
    ctx: RenderContext,
    x: float,
    y: float,
    text: str,
    opacity: float,
    *,
    accent: bool = True,
) -> float:
    """Accent dash + tracked label; returns the height it occupies."""

    font = _font(ctx, "bold", _u(ctx, 25))
    color = ctx.palette.accent if accent else ctx.palette.ink_muted
    dash_w = _u(ctx, 34)
    dash_h = max(2, _u(ctx, 4))
    if opacity > 0.004:
        draw.rounded_rectangle(
            (round(x), round(y + font.size * 0.52), round(x + dash_w), round(y + font.size * 0.52) + dash_h),
            radius=dash_h // 2,
            fill=canvas.rgba(color, opacity),
        )
        _text(
            draw,
            x + dash_w + _u(ctx, 16),
            y,
            text,
            font,
            color,
            opacity,
            tracking=font.size * 0.24,
        )
    return font.size


def _fit_role(
    ctx: RenderContext,
    text: str,
    *,
    weight: str,
    role: str,
    max_width: float,
    max_lines: int,
    min_ratio: float = 0.6,
) -> tuple[int, ImageFont.FreeTypeFont, list[str]]:
    return fit_text(
        text,
        weight=weight,
        family=ctx.family,
        max_width=max_width,
        max_lines=max_lines,
        start_role=role,
        unit=ctx.unit,
        min_role_ratio=min_ratio,
    )


# --------------------------------------------------------------------------- #
# title
# --------------------------------------------------------------------------- #


def render_title(ctx: RenderContext, content: TitleContent, t: float, duration: float, seed: int) -> Image.Image:
    frame, draw = _frame(ctx, t, duration, seed)
    pal, safe = ctx.palette, ctx.safe
    left, cw = safe.left, ctx.content_width

    eyebrow_h = _u(ctx, 25) if content.eyebrow else 0
    eyebrow_gap = _u(ctx, 34) if content.eyebrow else 0
    head_size, head_font, head_lines = _fit_role(
        ctx, content.headline, weight="bold", role="h1", max_width=cw, max_lines=3
    )
    line_h = round(head_size * 1.16)
    rule_gap = _u(ctx, 36)
    rule_h = max(4, _u(ctx, 7))
    sub_gap = _u(ctx, 44) if content.subhead else 0
    sub_size, sub_font, sub_lines = (
        _fit_role(ctx, content.subhead, weight="regular", role="body", max_width=cw, max_lines=2)
        if content.subhead
        else (0, None, [])
    )
    sub_line_h = round(sub_size * 1.42) if sub_lines else 0
    sub_h = sub_line_h * len(sub_lines)

    block_h = eyebrow_h + eyebrow_gap + line_h * len(head_lines) + rule_gap + rule_h + sub_gap + sub_h
    top = safe.top + ctx.content_height * 0.44 - block_h / 2.0
    cursor = top

    if content.eyebrow:
        _labeled_eyebrow(draw, ctx, left, cursor + rise(t, 0.06, _u(ctx, 14)), content.eyebrow, fade_in(t, 0.06))
        cursor += eyebrow_h + eyebrow_gap

    for index, line in enumerate(head_lines):
        delay = 0.16 + index * 0.09
        opacity = fade_in(t, delay, 0.36)
        _text(
            draw,
            left,
            cursor + line_h * index + rise(t, delay, _u(ctx, 36)),
            line,
            head_font,
            pal.ink,
            opacity,
        )
    cursor += line_h * len(head_lines) + rule_gap

    # Accent rule grows from the left once the headline has landed.
    rule_progress = ease_out_expo(progress(t, 0.32 + 0.09 * len(head_lines), 0.6))
    rule_w = _u(ctx, 88) * rule_progress
    if rule_w > 1:
        draw.rounded_rectangle(
            (left, round(cursor), round(left + rule_w), round(cursor) + rule_h),
            radius=rule_h // 2,
            fill=canvas.rgba(pal.accent, 1.0),
        )
    cursor += rule_h + sub_gap

    if sub_lines and sub_font is not None:
        delay = 0.36 + 0.09 * len(head_lines)
        for index, line in enumerate(sub_lines):
            _text(
                draw,
                left,
                cursor + sub_line_h * index + rise(t, delay, _u(ctx, 20)),
                line,
                sub_font,
                pal.ink_muted,
                fade_in(t, delay, 0.36),
            )
    return frame


# --------------------------------------------------------------------------- #
# statement — kinetic sentence
# --------------------------------------------------------------------------- #


def _emphasis_ranges(text: str, emphasis: list[str]) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for item in emphasis:
        start = 0
        while True:
            found = text.find(item, start)
            if found < 0:
                break
            ranges.append((found, found + len(item)))
            start = found + max(1, len(item))
    return ranges


def _statement_layout(
    ctx: RenderContext, content: StatementContent
) -> tuple[ImageFont.FreeTypeFont, int, list[list[TextToken]]]:
    cw = ctx.content_width
    max_width = cw * 0.98
    size = type_size("h2", ctx.unit)
    floor = round(size * 0.56)
    tokens = tokenize(content.text)
    while True:
        font = _font(ctx, "bold", size)
        lines = wrap_tokens(tokens, font, max_width)
        last_width = (
            sum(font.getlength(token.text) for token in lines[-1] if not token.space)
            if lines
            else 0.0
        )
        too_many = len(lines) > 4
        orphan = len(lines) > 1 and last_width < max_width * 0.2
        if size <= floor or (not too_many and not orphan):
            return font, size, lines
        size = max(floor, size - max(1, round(size * 0.05)))


def render_statement(
    ctx: RenderContext, content: StatementContent, t: float, duration: float, seed: int
) -> Image.Image:
    frame, draw = _frame(ctx, t, duration, seed)
    pal, safe = ctx.palette, ctx.safe
    font, size, lines = _statement_layout(ctx, content)
    line_h = round(size * 1.32)
    ranges = _emphasis_ranges(content.text, content.emphasis)
    space_w = font.getlength(" ")
    centre_x = safe.left + ctx.content_width / 2.0

    block_h = line_h * len(lines)
    top = safe.top + ctx.content_height * 0.45 - block_h / 2.0

    total_tokens = sum(1 for line in lines for token in line if not token.space)
    step = min(0.026, 0.62 / max(1, total_tokens - 1))
    index = 0
    for row, line in enumerate(lines):
        line_width = sum(space_w if token.space else font.getlength(token.text) for token in line)
        cursor = centre_x - line_width / 2.0
        y = top + row * line_h
        for token in line:
            if token.space:
                cursor += space_w
                continue
            delay = 0.1 + index * step
            opacity = fade_in(t, delay, 0.3)
            dy = rise(t, delay, _u(ctx, 30), 0.5)
            emphasised = any(token.start < end and token.end > start for start, end in ranges)
            _text(draw, cursor, y + dy, token.text, font, pal.accent if emphasised else pal.ink, opacity)
            cursor += font.getlength(token.text)
            index += 1

    if content.footnote:
        foot_font = _font(ctx, "regular", type_size("micro", ctx.unit))
        _text(
            draw,
            safe.left,
            safe.bottom - foot_font.size * 1.3 + rise(t, 0.55, _u(ctx, 10)),
            content.footnote,
            foot_font,
            pal.ink_muted,
            fade_in(t, 0.55, 0.36) * 0.9,
        )
    return frame


# --------------------------------------------------------------------------- #
# stat — one number, counted up
# --------------------------------------------------------------------------- #


def _format_number(value: float, decimals: int) -> str:
    return f"{value:,.{decimals}f}"


def _fit_stat_number(
    ctx: RenderContext, final_text: str, *, weight: str = "bold", role: str = "display", max_width: float
) -> ImageFont.FreeTypeFont:
    size = type_size(role, ctx.unit)
    floor = round(size * 0.3)
    while True:
        font = _font(ctx, weight, size)
        if font.getlength(final_text) <= max_width or size <= floor:
            return font
        size = max(floor, round(size * 0.9))


def render_stat(ctx: RenderContext, content: StatContent, t: float, duration: float, seed: int) -> Image.Image:
    frame, draw = _frame(ctx, t, duration, seed)
    pal, safe = ctx.palette, ctx.safe
    cw = ctx.content_width
    centre_x = safe.left + cw / 2.0

    final_digits = _format_number(content.value, content.decimals)
    prefix = content.prefix or ""
    suffix = content.suffix or ""
    probe_text = f"{prefix}{final_digits}{suffix}"
    big_font = _fit_stat_number(ctx, probe_text, max_width=cw * 0.96)
    small_size = max(10, round(big_font.size * 0.44))
    small_font = _font(ctx, "bold", small_size)

    count = ease_out_expo(progress(t, 0.18, 1.05))
    shown_value = content.value if count >= 1.0 else content.value * count
    shown_digits = _format_number(shown_value, content.decimals)

    digits_w = big_font.getlength(shown_digits)
    prefix_w = small_font.getlength(prefix) if prefix else 0.0
    suffix_w = small_font.getlength(suffix) if suffix else 0.0
    gap = _u(ctx, 8)
    total_w = prefix_w + (gap if prefix else 0) + digits_w + (gap if suffix else 0) + suffix_w
    x = centre_x - total_w / 2.0

    baseline = safe.top + ctx.content_height * 0.43
    slide = rise(t, 0.08, _u(ctx, 26), 0.6)
    digits_opacity = fade_in(t, 0.08, 0.34)
    if digits_opacity > 0.004:
        digits_color = canvas.rgba(pal.ink, digits_opacity)
        accent_color = canvas.rgba(pal.accent, digits_opacity)
        cursor = x
        if prefix:
            draw.text((cursor, baseline + slide), prefix, font=small_font, fill=accent_color, anchor="ls")
            cursor += prefix_w + gap
        draw.text((cursor, baseline + slide), shown_digits, font=big_font, fill=digits_color, anchor="ls")
        cursor += digits_w + (gap if suffix else 0)
        if suffix:
            draw.text((cursor, baseline + slide), suffix, font=small_font, fill=accent_color, anchor="ls")

    label_size, label_font, label_lines = _fit_role(
        ctx, content.label, weight="bold", role="h3", max_width=cw, max_lines=2
    )
    label_line_h = round(label_size * 1.24)
    label_top = baseline + _u(ctx, 52)
    for index, line in enumerate(label_lines):
        delay = 0.5 + index * 0.07
        _text(
            draw,
            centre_x,
            label_top + index * label_line_h + rise(t, delay, _u(ctx, 22), 0.55),
            line,
            label_font,
            pal.ink,
            fade_in(t, delay, 0.34),
            anchor_x="m",
        )
    cursor = label_top + label_line_h * len(label_lines)

    if content.context:
        context_size, context_font, context_lines = _fit_role(
            ctx, content.context, weight="regular", role="small", max_width=cw * 0.96, max_lines=2
        )
        context_line_h = round(context_size * 1.45)
        cursor += _u(ctx, 20)
        for index, line in enumerate(context_lines):
            delay = 0.64 + index * 0.06
            _text(
                draw,
                centre_x,
                cursor + index * context_line_h + rise(t, delay, _u(ctx, 16), 0.5),
                line,
                context_font,
                pal.ink_muted,
                fade_in(t, delay, 0.34),
                anchor_x="m",
            )
    return frame


# --------------------------------------------------------------------------- #
# bars — horizontal bar chart
# --------------------------------------------------------------------------- #


def render_bars(ctx: RenderContext, content: BarsContent, t: float, duration: float, seed: int) -> Image.Image:
    frame, draw = _frame(ctx, t, duration, seed)
    pal, safe = ctx.palette, ctx.safe
    left, cw = safe.left, ctx.content_width
    cursor = safe.top

    if content.title:
        title_size, title_font, title_lines = _fit_role(
            ctx, content.title, weight="bold", role="h3", max_width=cw, max_lines=2
        )
        for index, line in enumerate(title_lines):
            _text(
                draw,
                left,
                cursor + index * round(title_size * 1.24) + rise(t, 0.04, _u(ctx, 18)),
                line,
                title_font,
                pal.ink,
                fade_in(t, 0.04, 0.34),
            )
        cursor += round(title_size * 1.24) * len(title_lines) + _u(ctx, 70)

    rows = content.items
    max_value = max(item.value for item in rows)
    available = safe.bottom - cursor
    row_h = available / max(len(rows), 1)
    label_size = min(type_size("small", ctx.unit), round(row_h * 0.3))
    label_font = _font(ctx, "bold", label_size)
    value_font = _font(ctx, "bold", label_size)
    bar_h = max(8, min(_u(ctx, 24), round(row_h * 0.22)))
    label_to_bar = _u(ctx, 18)
    head_block = label_size + label_to_bar + bar_h

    for index, item in enumerate(rows):
        row_top = cursor + index * row_h
        content_top = row_top + (row_h - head_block) / 2.0 - _u(ctx, 8)
        delay = 0.12 + index * 0.09
        opacity = fade_in(t, delay, 0.32)
        dy = rise(t, delay, _u(ctx, 18), 0.5)
        highlighted = content.highlight_index == index
        bar_color = pal.accent if highlighted else mix(pal.ink, pal.bg_bottom, 0.35)

        _text(draw, left, content_top + dy, item.label, label_font, pal.ink, opacity)

        grow = ease_out_expo(progress(t, delay + 0.04, 0.75))
        shown_value = item.value if grow >= 1.0 else item.value * grow
        value_text = _format_number(shown_value, content.decimals) + (content.suffix or "")
        _text(
            draw,
            safe.right,
            content_top + dy,
            value_text,
            value_font,
            pal.accent if highlighted else pal.ink,
            opacity,
            anchor_x="r",
        )

        track_y = content_top + label_size + label_to_bar
        track_box = (left, track_y, safe.right, track_y + bar_h)
        if opacity > 0.004:
            draw.rounded_rectangle(
                (round(left), round(track_y), round(safe.right), round(track_y + bar_h)),
                radius=bar_h // 2,
                fill=canvas.rgba(pal.surface, opacity * 0.9),
            )
            fill_w = cw * (item.value / max_value) * grow
            if fill_w >= 1.0:
                fill_w = max(min(fill_w, cw), min(cw, bar_h * 1.2)) if grow > 0.02 else 0.0
                if fill_w > 0.5:
                    draw.rounded_rectangle(
                        (round(left), round(track_y), round(left + fill_w), round(track_y + bar_h)),
                        radius=bar_h // 2,
                        fill=canvas.rgba(bar_color, opacity),
                    )
        _ = track_box
    return frame


# --------------------------------------------------------------------------- #
# list — numbered / bulleted checklist
# --------------------------------------------------------------------------- #


def render_list(ctx: RenderContext, content: ListContent, t: float, duration: float, seed: int) -> Image.Image:
    frame, draw = _frame(ctx, t, duration, seed)
    pal, safe = ctx.palette, ctx.safe
    left, cw = safe.left, ctx.content_width
    cursor = safe.top

    if content.title:
        title_size, title_font, title_lines = _fit_role(
            ctx, content.title, weight="bold", role="h3", max_width=cw, max_lines=2
        )
        for index, line in enumerate(title_lines):
            _text(
                draw,
                left,
                cursor + index * round(title_size * 1.24) + rise(t, 0.04, _u(ctx, 18)),
                line,
                title_font,
                pal.ink,
                fade_in(t, 0.04, 0.34),
            )
        cursor += round(title_size * 1.24) * len(title_lines) + _u(ctx, 64)

    gutter = _u(ctx, 104) if content.numbered else _u(ctx, 56)
    text_width_limit = cw - gutter
    item_size = type_size("body", ctx.unit)
    item_font = _font(ctx, "regular", item_size)
    line_h = round(item_size * 1.34)
    row_gap = _u(ctx, 30)

    # Fit each row into at most two lines, shrinking uniformly if the column is long.
    while True:
        item_font = _font(ctx, "regular", item_size)
        line_h = round(item_size * 1.34)
        wrapped = [wrap_tokens(tokenize(item), item_font, text_width_limit) for item in content.items]
        heights = [len(lines) * line_h for lines in wrapped]
        total = sum(heights) + row_gap * (len(heights) - 1)
        if total <= safe.bottom - cursor or item_size <= round(type_size("body", ctx.unit) * 0.62):
            break
        item_size -= max(1, round(item_size * 0.05))

    start_y = cursor + (safe.bottom - cursor - total) * 0.4
    numeral_font = _font(ctx, "bold", max(12, round(item_size * 0.66)))
    y = start_y
    for index, lines in enumerate(wrapped):
        delay = 0.12 + index * 0.1
        opacity = fade_in(t, delay, 0.32)
        dx = drift(t, delay, _u(ctx, 26), 0.55)
        marker_y = y + round(line_h * 0.12)
        if content.numbered:
            _text(
                draw,
                left + dx,
                marker_y,
                f"{index + 1:02d}",
                numeral_font,
                pal.accent,
                opacity,
                tracking=numeral_font.size * 0.06,
            )
        else:
            dot = max(6, _u(ctx, 12))
            if opacity > 0.004:
                draw.rounded_rectangle(
                    (round(left + dx), round(marker_y + numeral_font.size * 0.28),
                     round(left + dx + dot), round(marker_y + numeral_font.size * 0.28 + dot)),
                    radius=dot // 2,
                    fill=canvas.rgba(pal.accent, opacity),
                )
        for row, line in enumerate(lines):
            _text(
                draw,
                left + gutter + dx,
                y + row * line_h,
                line_text(line),
                item_font,
                pal.ink,
                opacity,
            )
        row_height = heights[index]
        if index < len(wrapped) - 1:
            rule_y = y + row_height + row_gap / 2.0
            if opacity > 0.004:
                grow = ease_out_expo(progress(t, delay + 0.1, 0.6))
                canvas.hairline(
                    draw,
                    rule_y,
                    left,
                    left + cw * grow,
                    canvas.rgba(pal.hairline, opacity * 0.8),
                    1 if ctx.unit < 1 else 2,
                )
        y += row_height + row_gap
    return frame


# --------------------------------------------------------------------------- #
# compare — two sides
# --------------------------------------------------------------------------- #


def _wrapped_height(wrapped: list[list[TextToken]], line_h: int, item_gap: int) -> int:
    return sum(len(lines) * line_h for lines in wrapped) + item_gap * (len(wrapped) - 1)


def _wrapped_height(wrapped: list[list[TextToken]], line_h: int, item_gap: int) -> int:
    return sum(len(lines) * line_h for lines in wrapped) + item_gap * (len(wrapped) - 1)


def _compare_card_layout(
    ctx: RenderContext,
    content: CompareContent,
    inner_width: float,
    max_inner_height: float,
) -> tuple[int, ImageFont.FreeTypeFont, list[list[list[TextToken]]], list[list[list[TextToken]]], int]:
    """Choose an item size that fits both columns; return size, font, wrapped items."""

    start = round(40 * ctx.unit)
    floor = round(start * 0.66)
    size = start
    while True:
        font = _font(ctx, "regular", size)
        line_h = round(size * 1.38)
        item_gap = round(size * 0.55)
        wrapped_left = [wrap_tokens(tokenize(item), font, inner_width - _u(ctx, 34)) for item in content.left.items]
        wrapped_right = [wrap_tokens(tokenize(item), font, inner_width - _u(ctx, 34)) for item in content.right.items]

        needed = max(
            _wrapped_height(wrapped_left, line_h, item_gap),
            _wrapped_height(wrapped_right, line_h, item_gap),
        )
        if needed <= max_inner_height or size <= floor:
            return size, font, wrapped_left, wrapped_right, needed
        size = max(floor, round(size * 0.93))


def render_compare(ctx: RenderContext, content: CompareContent, t: float, duration: float, seed: int) -> Image.Image:
    frame, draw = _frame(ctx, t, duration, seed)
    pal, safe = ctx.palette, ctx.safe
    pad = _u(ctx, 44)
    gap = _u(ctx, 36)
    radius = _u(ctx, 30)
    heading_size = round(46 * ctx.unit)
    heading_font = _font(ctx, "bold", heading_size)
    heading_h = round(heading_size * 1.24)
    rule_gap = _u(ctx, 18)
    rule_h = max(3, _u(ctx, 5))
    items_top_gap = _u(ctx, 40)

    if ctx.portrait:
        card_w = ctx.content_width
        stack_gap = _u(ctx, 36)
        max_h = (ctx.content_height - stack_gap) / 2.0
        inner_w = card_w - pad * 2
    else:
        stack_gap = 0
        card_w = (ctx.content_width - gap) / 2.0
        max_h = ctx.content_height * 0.86
        inner_w = card_w - pad * 2

    max_inner = max_h - pad * 2 - heading_h - rule_gap - rule_h - items_top_gap
    item_size, item_font, left_wrapped, right_wrapped, items_h = _compare_card_layout(
        ctx, content, inner_w, max_inner
    )
    card_h = pad * 2 + heading_h + rule_gap + rule_h + items_top_gap + items_h
    card_h = min(card_h, max_h)

    if ctx.portrait:
        top = safe.top + (ctx.content_height - (card_h * 2 + stack_gap)) / 2.0
        boxes = [
            (safe.left, top, safe.left + card_w, top + card_h),
            (safe.left, top + card_h + stack_gap, safe.left + card_w, top + card_h * 2 + stack_gap),
        ]
        axes = ("y", "y")
        directions = (-1, 1)
    else:
        top = safe.top + (ctx.content_height - card_h) / 2.0
        boxes = [
            (safe.left, top, safe.left + card_w, top + card_h),
            (safe.left + card_w + gap, top, safe.right, top + card_h),
        ]
        axes = ("x", "x")
        directions = (-1, 1)

    sides = (content.left, content.right)
    wrapped_sides = (left_wrapped, right_wrapped)
    item_line_h = round(item_size * 1.38)
    item_gap = round(item_size * 0.55)

    for side_index, side in enumerate(sides):
        box = boxes[side_index]
        delay = 0.08 + side_index * 0.1
        opacity = fade_in(t, delay, 0.36)
        axis = axes[side_index]
        direction = directions[side_index]
        travel = _u(ctx, 42) * direction
        offset = (1.0 - ease_out_expo(progress(t, delay, 0.65))) * travel
        dx = offset if axis == "x" else 0.0
        dy = offset if axis == "y" else 0.0
        marker = pal.accent if side_index == 0 else mix(pal.ink, pal.bg_bottom, 0.25)

        if opacity > 0.004:
            draw.rounded_rectangle(
                (round(box[0] + dx), round(box[1] + dy), round(box[2] + dx), round(box[3] + dy)),
                radius=radius,
                fill=canvas.rgba(pal.surface, opacity * 0.94),
                outline=canvas.rgba(pal.hairline, opacity * 0.9),
                width=max(1, _u(ctx, 2)),
            )
            heading_x = box[0] + dx + pad
            heading_y = box[1] + dy + pad
            _text(draw, heading_x, heading_y, side.title, heading_font, pal.ink, opacity)
            rule_y = heading_y + heading_h + rule_gap
            draw.rounded_rectangle(
                (round(heading_x), round(rule_y), round(heading_x + _u(ctx, 44)), round(rule_y) + rule_h),
                radius=rule_h // 2,
                fill=canvas.rgba(marker, opacity),
            )
            y = rule_y + rule_h + items_top_gap
            bullet = max(6, _u(ctx, 10))
            for item_index, lines in enumerate(wrapped_sides[side_index]):
                item_delay = delay + 0.28 + item_index * 0.08
                item_opacity = fade_in(t, item_delay, 0.3)
                item_dx = drift(t, item_delay, _u(ctx, 14), 0.5)
                _ = item_dx
                bullet_y = y + round(item_size * 0.52)
                if item_opacity > 0.004:
                    draw.rounded_rectangle(
                        (round(heading_x + item_dx), round(bullet_y),
                         round(heading_x + item_dx + bullet), round(bullet_y + bullet)),
                        radius=bullet // 2,
                        fill=canvas.rgba(marker, item_opacity),
                    )
                for row, line in enumerate(lines):
                    _text(
                        draw,
                        heading_x + _u(ctx, 34) + item_dx,
                        y + row * item_line_h,
                        line_text(line),
                        item_font,
                        pal.ink,
                        opacity * item_opacity,
                    )
                y += len(lines) * item_line_h + item_gap
    return frame


# --------------------------------------------------------------------------- #
# quote
# --------------------------------------------------------------------------- #


def render_quote(ctx: RenderContext, content: QuoteContent, t: float, duration: float, seed: int) -> Image.Image:
    frame, draw = _frame(ctx, t, duration, seed)
    pal, safe = ctx.palette, ctx.safe
    left, cw = safe.left, ctx.content_width

    quote_size, quote_font, quote_lines = _fit_role(
        ctx, content.quote, weight="bold", role="h2", max_width=cw, max_lines=5, min_ratio=0.58
    )
    line_h = round(quote_size * 1.36)
    attribution_size, attribution_font, _ = _fit_role(
        ctx, content.attribution, weight="bold", role="small", max_width=cw * 0.8, max_lines=1
    )
    role_font = _font(ctx, "regular", type_size("micro", ctx.unit))
    attr_gap = _u(ctx, 54)
    attr_h = attribution_size + (_u(ctx, 12) + role_font.size if content.role else 0)
    mark_size = round(quote_size * 2.5)
    mark_font = _font(ctx, "bold", mark_size)
    mark_h = round(mark_size * 0.72)
    mark_gap = _u(ctx, 6)

    block_h = mark_h + mark_gap + line_h * len(quote_lines) + attr_gap + attr_h
    top = safe.top + ctx.content_height * 0.44 - block_h / 2.0

    # Decorative opening mark: fades and settles slightly on entry.
    mark_opacity = fade_in(t, 0.05, 0.4)
    mark_settle = rise(t, 0.05, _u(ctx, 22), 0.7)
    _text(draw, left - _u(ctx, 8), top + mark_settle, "“", mark_font, pal.accent, mark_opacity * 0.95)
    _ = mark_h

    cursor = top + mark_h + mark_gap
    for index, line in enumerate(quote_lines):
        delay = 0.16 + index * 0.09
        _text(
            draw,
            left,
            cursor + index * line_h + rise(t, delay, _u(ctx, 28)),
            line,
            quote_font,
            pal.ink,
            fade_in(t, delay, 0.36),
        )
    cursor += line_h * len(quote_lines) + attr_gap

    attr_delay = 0.4 + 0.08 * len(quote_lines)
    attr_opacity = fade_in(t, attr_delay, 0.36)
    dash_progress = ease_out_expo(progress(t, attr_delay, 0.55))
    dash_w = _u(ctx, 44) * dash_progress
    if attr_opacity > 0.004 and dash_w > 1:
        dash_h = max(3, _u(ctx, 5))
        draw.rounded_rectangle(
            (left, round(cursor + attribution_size * 0.5), round(left + dash_w),
             round(cursor + attribution_size * 0.5) + dash_h),
            radius=dash_h // 2,
            fill=canvas.rgba(pal.accent, attr_opacity),
        )
    _text(
        draw,
        left + _u(ctx, 60),
        cursor + rise(t, attr_delay, _u(ctx, 16)),
        content.attribution,
        attribution_font,
        pal.ink,
        attr_opacity,
    )
    if content.role:
        _text(
            draw,
            left + _u(ctx, 60),
            cursor + attribution_size + _u(ctx, 12),
            content.role,
            role_font,
            pal.ink_muted,
            attr_opacity,
        )
    return frame


# --------------------------------------------------------------------------- #
# steps — vertical timeline
# --------------------------------------------------------------------------- #


def render_steps(ctx: RenderContext, content: StepsContent, t: float, duration: float, seed: int) -> Image.Image:
    frame, draw = _frame(ctx, t, duration, seed)
    pal, safe = ctx.palette, ctx.safe
    left, cw = safe.left, ctx.content_width
    cursor = safe.top

    if content.title:
        title_size, title_font, title_lines = _fit_role(
            ctx, content.title, weight="bold", role="h3", max_width=cw, max_lines=2
        )
        for index, line in enumerate(title_lines):
            _text(
                draw,
                left,
                cursor + index * round(title_size * 1.24) + rise(t, 0.04, _u(ctx, 18)),
                line,
                title_font,
                pal.ink,
                fade_in(t, 0.04, 0.34),
            )
        cursor += round(title_size * 1.24) * len(title_lines) + _u(ctx, 76)

    node_x = left + _u(ctx, 26)
    text_x = node_x + _u(ctx, 58)
    text_width_limit = safe.right - text_x
    step_title_font = _font(ctx, "bold", round(46 * ctx.unit))
    step_title_size = step_title_font.size
    detail_font = _font(ctx, "regular", type_size("small", ctx.unit))
    detail_line_h = round(detail_font.size * 1.45)
    row_pad = _u(ctx, 64)

    rows: list[tuple[list[str], list[str], int]] = []
    for step in content.steps:
        fitted_size, fitted_font, title_lines = _fit_role(
            ctx, step.title, weight="bold", role="h3", max_width=text_width_limit, max_lines=1
        )
        detail_lines = (
            [line_text(line) for line in wrap_tokens(tokenize(step.detail), detail_font, text_width_limit)]
            if step.detail
            else []
        )
        body_h = fitted_size + (round(detail_font.size * 0.55) + detail_line_h * len(detail_lines) if detail_lines else 0)
        rows.append((title_lines, detail_lines, body_h, fitted_size, fitted_font))  # type: ignore[arg-type]

    total_h = sum(row[2] for row in rows) + row_pad * (len(rows) - 1)
    start_y = cursor + (safe.bottom - cursor - total_h) / 2.0

    count = len(rows)
    units_span = count - 1
    rail_span_time = min(max(0.9, 0.42 * units_span), max(0.6, duration * 0.55))
    rail_start = 0.22
    units = ease_in_out_cubic(progress(t, rail_start, rail_span_time)) * units_span

    node_centres = []
    y = start_y
    for title_lines, detail_lines, body_h, fitted_size, fitted_font in rows:  # type: ignore[misc]
        node_centres.append(y + round(step_title_size * 0.52))
        y += body_h + row_pad

    if count >= 2:
        rail_top = node_centres[0]
        rail_bottom = node_centres[-1]
        line_w = max(2, _u(ctx, 3))
        draw.rounded_rectangle(
            (round(node_x - line_w / 2), round(rail_top), round(node_x - line_w / 2) + line_w, round(rail_bottom)),
            radius=line_w // 2,
            fill=canvas.rgba(pal.hairline, 0.9),
        )
        rail_y = rail_top + (rail_bottom - rail_top) * (units / units_span)
        if rail_y > rail_top + 1:
            draw.rounded_rectangle(
                (round(node_x - line_w / 2), round(rail_top), round(node_x - line_w / 2) + line_w, round(rail_y)),
                radius=line_w // 2,
                fill=canvas.rgba(pal.accent, 1.0),
            )

    y = start_y
    radius = max(7, _u(ctx, 13))
    for index, (title_lines, detail_lines, body_h, fitted_size, fitted_font) in enumerate(rows):  # type: ignore[misc]
        centre_y = node_centres[index]
        pop = ease_out_back(clamp01((units - index + 0.5) / 0.7))
        if index == 0 and units <= 0:
            pop = ease_out_back(clamp01(progress(t, rail_start - 0.12, 0.45)))
        node_r = radius * max(0.55, min(pop, 1.12))
        if pop >= 0.5:
            draw.ellipse(
                (round(node_x - node_r), round(centre_y - node_r), round(node_x + node_r), round(centre_y + node_r)),
                fill=canvas.rgba(pal.accent, 1.0),
            )
            inner = node_r * 0.36
            draw.ellipse(
                (round(node_x - inner), round(centre_y - inner), round(node_x + inner), round(centre_y + inner)),
                fill=canvas.rgba(pal.bg_bottom, 1.0),
            )
        else:
            ring = max(2, _u(ctx, 3))
            draw.ellipse(
                (round(node_x - radius), round(centre_y - radius), round(node_x + radius), round(centre_y + radius)),
                fill=canvas.rgba(pal.surface, 1.0),
                outline=canvas.rgba(pal.hairline, 1.0),
                width=ring,
            )

        reveal = clamp01(units - index + 0.15)
        opacity = ease_out_cubic(reveal)
        dy = (1.0 - ease_out_expo(reveal)) * _u(ctx, 22)
        _text(draw, text_x, y + dy, title_lines[0], fitted_font, pal.ink, opacity)
        detail_y = y + fitted_size + round(detail_font.size * 0.55)
        for row, line in enumerate(detail_lines):
            _text(draw, text_x, detail_y + row * detail_line_h + dy, line, detail_font, pal.ink_muted, opacity)
        y += body_h + row_pad
    return frame


# --------------------------------------------------------------------------- #
# chapter
# --------------------------------------------------------------------------- #


def render_chapter(ctx: RenderContext, content: ChapterContent, t: float, duration: float, seed: int) -> Image.Image:
    frame, draw = _frame(ctx, t, duration, seed)
    pal, safe = ctx.palette, ctx.safe
    left, cw = safe.left, ctx.content_width

    # The chapter numeral is a watermark in the lower-right corner; the title
    # block lives in the upper half so the two never fight for the same pixels.
    numeral_font = _font(ctx, "bold", round(min(ctx.width, ctx.height) * 0.43))
    numeral_opacity = fade_in(t, 0.05, 0.55) * 0.2
    numeral_slide = drift(t, 0.05, _u(ctx, 56), 0.9)
    if numeral_opacity > 0.003:
        draw.text(
            (safe.right + numeral_slide, safe.bottom - round(0.055 * ctx.height)),
            f"{content.index:02d}",
            font=numeral_font,
            fill=canvas.rgba(pal.accent, numeral_opacity),
            anchor="rs",
        )

    title_size, title_font, title_lines = _fit_role(
        ctx,
        content.title,
        weight="bold",
        role="h1",
        max_width=cw,
        max_lines=2,
        min_ratio=0.44,
    )
    line_h = round(title_size * 1.16)
    sub_font = _font(ctx, "regular", type_size("small", ctx.unit))
    sub_lines = (
        [line_text(line) for line in wrap_tokens(tokenize(content.subtitle), sub_font, cw)]
        if content.subtitle
        else []
    )
    rule_gap = _u(ctx, 40)
    sub_gap = _u(ctx, 30) if sub_lines else 0
    rule_h = max(4, _u(ctx, 7))
    block_h = rule_h + rule_gap + line_h * len(title_lines) + sub_gap + round(sub_font.size * 1.45) * len(sub_lines)
    top = safe.top + ctx.content_height * 0.38 - block_h / 2.0

    rule_progress = ease_out_expo(progress(t, 0.08, 0.55))
    rule_w = _u(ctx, 64) * rule_progress
    if rule_w > 1:
        draw.rounded_rectangle(
            (left, round(top), round(left + rule_w), round(top) + rule_h),
            radius=rule_h // 2,
            fill=canvas.rgba(pal.accent, 1.0),
        )
    cursor = top + rule_h + rule_gap
    for index, line in enumerate(title_lines):
        delay = 0.16 + index * 0.09
        _text(
            draw,
            left,
            cursor + index * line_h + rise(t, delay, _u(ctx, 32)),
            line,
            title_font,
            pal.ink,
            fade_in(t, delay, 0.36),
        )
    cursor += line_h * len(title_lines) + sub_gap
    for index, line in enumerate(sub_lines):
        delay = 0.32 + 0.09 * len(title_lines) + index * 0.07
        _text(
            draw,
            left,
            cursor + index * round(sub_font.size * 1.45) + rise(t, delay, _u(ctx, 18)),
            line,
            sub_font,
            pal.ink_muted,
            fade_in(t, delay, 0.36),
        )
    return frame


# --------------------------------------------------------------------------- #
# image — full-bleed still with a slow push-in
# --------------------------------------------------------------------------- #


def render_image(ctx: RenderContext, content: ImageContent, t: float, duration: float, seed: int) -> Image.Image:
    path = ctx.assets.get(content.image_asset_id)
    if not path:
        raise MotionAssetError(
            f"scene image asset {content.image_asset_id!r} has no local file for this render"
        )
    source = canvas.cover_source(path, ctx.width, ctx.height, content.focus)
    zoom = 1.0 + 0.08 * clamp01(t / max(duration, 0.001))
    pan_y = -0.02 + 0.04 * clamp01(t / max(duration, 0.001)) if content.focus == "center" else 0.0
    frame = canvas.ken_burns_frame(source, ctx.width, ctx.height, zoom=zoom, pan_x=0.0, pan_y=pan_y)
    frame.alpha_composite(canvas.vignette_layer(ctx.width, ctx.height, strength=0.8))

    draw = ImageDraw.Draw(frame, "RGBA")
    pal, safe = ctx.palette, ctx.safe
    left, cw = safe.left, ctx.content_width
    has_headline = bool(content.headline)
    has_caption = bool(content.caption)
    if has_headline or has_caption:
        frame.alpha_composite(canvas.shade_layer(ctx.width, ctx.height, 20, 232))

    cursor_bottom = float(safe.bottom)
    if has_caption:
        caption_font = _font(ctx, "bold", type_size("small", ctx.unit))
        caption_lines = [line_text(line) for line in wrap_tokens(tokenize(content.caption or ""), caption_font, cw)]
        caption_line_h = round(caption_font.size * 1.42)
        block_h = caption_line_h * len(caption_lines)
        top = cursor_bottom - block_h
        delay = 0.46
        for index, line in enumerate(caption_lines):
            _text(
                draw,
                left,
                top + index * caption_line_h + rise(t, delay, _u(ctx, 16)),
                line,
                caption_font,
                pal.accent,
                fade_in(t, delay, 0.36),
            )
        cursor_bottom = top - _u(ctx, 30)

    if has_headline:
        head_size, head_font, head_lines = _fit_role(
            ctx, content.headline or "", weight="bold", role="h2", max_width=cw, max_lines=3, min_ratio=0.6
        )
        line_h = round(head_size * 1.22)
        top = cursor_bottom - line_h * len(head_lines)
        for index, line in enumerate(head_lines):
            delay = 0.3 + index * 0.09
            _text(
                draw,
                left,
                top + index * line_h + rise(t, delay, _u(ctx, 30)),
                line,
                head_font,
                pal.ink,
                fade_in(t, delay, 0.36),
            )
    return frame


# --------------------------------------------------------------------------- #
# outro
# --------------------------------------------------------------------------- #


def render_outro(ctx: RenderContext, content: OutroContent, t: float, duration: float, seed: int) -> Image.Image:
    frame, draw = _frame(ctx, t, duration, seed)
    pal, safe = ctx.palette, ctx.safe
    cw = ctx.content_width
    centre_x = safe.left + cw / 2.0

    head_size, head_font, head_lines = _fit_role(
        ctx, content.headline, weight="bold", role="h1", max_width=cw, max_lines=2
    )
    line_h = round(head_size * 1.16)
    brand_font = _font(ctx, "bold", type_size("label", ctx.unit))
    sub_font = _font(ctx, "regular", type_size("small", ctx.unit))
    sub_lines = (
        [line_text(line) for line in wrap_tokens(tokenize(content.subline), sub_font, cw * 0.94)]
        if content.subline
        else []
    )
    brand_h = brand_font.size + _u(ctx, 40) if content.brand else 0
    rule_gap = _u(ctx, 38)
    rule_h = max(4, _u(ctx, 7))
    sub_gap = _u(ctx, 36) if sub_lines else 0
    sub_line_h = round(sub_font.size * 1.45)
    block_h = brand_h + line_h * len(head_lines) + rule_gap + rule_h + sub_gap + sub_line_h * len(sub_lines)
    top = safe.top + ctx.content_height * 0.46 - block_h / 2.0
    cursor = top

    if content.brand:
        _text(
            draw,
            centre_x,
            cursor + rise(t, 0.04, _u(ctx, 12)),
            content.brand,
            brand_font,
            pal.accent,
            fade_in(t, 0.04, 0.36),
            anchor_x="m",
            tracking=brand_font.size * 0.26,
        )
        cursor += brand_h

    for index, line in enumerate(head_lines):
        delay = 0.14 + index * 0.09
        _text(
            draw,
            centre_x,
            cursor + index * line_h + rise(t, delay, _u(ctx, 34)),
            line,
            head_font,
            pal.ink,
            fade_in(t, delay, 0.36),
            anchor_x="m",
        )
    cursor += line_h * len(head_lines) + rule_gap

    rule_progress = ease_out_expo(progress(t, 0.32 + 0.09 * len(head_lines), 0.6))
    rule_w = _u(ctx, 76) * rule_progress
    if rule_w > 1:
        draw.rounded_rectangle(
            (round(centre_x - rule_w / 2), round(cursor), round(centre_x + rule_w / 2), round(cursor) + rule_h),
            radius=rule_h // 2,
            fill=canvas.rgba(pal.accent, 1.0),
        )
    cursor += rule_h + sub_gap

    for index, line in enumerate(sub_lines):
        delay = 0.38 + 0.09 * len(head_lines) + index * 0.07
        _text(
            draw,
            centre_x,
            cursor + index * sub_line_h + rise(t, delay, _u(ctx, 18)),
            line,
            sub_font,
            pal.ink_muted,
            fade_in(t, delay, 0.36),
            anchor_x="m",
        )
    return frame


# --------------------------------------------------------------------------- #
# Registry
# --------------------------------------------------------------------------- #

SceneRenderer = Callable[[RenderContext, Any, float, float, int], Image.Image]

TEMPLATE_RENDERERS: dict[str, SceneRenderer] = {
    "title": render_title,
    "statement": render_statement,
    "stat": render_stat,
    "bars": render_bars,
    "list": render_list,
    "compare": render_compare,
    "quote": render_quote,
    "steps": render_steps,
    "chapter": render_chapter,
    "image": render_image,
    "outro": render_outro,
}

__all__ = [
    "TEMPLATE_RENDERERS",
    "MotionAssetError",
    "RenderContext",
    "SafeArea",
    "text_width",
]
