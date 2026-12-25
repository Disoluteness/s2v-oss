"""Raster helpers: cached backdrops, soft light, film grain, image fitting.

Everything expensive is cached per ``(palette, width, height)`` so the
per-frame cost stays in text and shape drawing. All effects are deterministic:
grain cycles through a fixed set of noise layers keyed by frame index, never
``random``.

The backdrop carries a baked, static dither (~1.5% amplitude). That is what
stops the dark gradient from banding in 8-bit H.264 — and because it is part of
the cached backdrop it costs no bitrate per frame. Per-frame *temporal* grain is
opt-in (``MotionRenderOptions.grain``): it is lovely on film and ruinous for a
typography clip, where noise the encoder must code on every frame multiplies the
bitrate by two orders of magnitude for a texture nobody asked to see.
"""

from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageDraw

from packages.motion_kit.theme import Color, Palette, resolve_palette

RGBA = tuple[int, int, int, int]


def rgba(color: Color, alpha: float = 1.0) -> RGBA:
    clamped = min(1.0, max(0.0, alpha))
    return (color[0], color[1], color[2], round(clamped * 255))


@lru_cache(maxsize=32)
def backdrop(palette_key: str, width: int, height: int) -> Image.Image:
    """Opaque vertical gradient with a baked, very soft corner vignette."""

    palette = resolve_palette(palette_key)
    strip = Image.new("RGB", (1, 160))
    pixels = strip.load()
    for row in range(160):
        t = row / 159.0
        # Ease the gradient so the middle holds the lighter stop a little longer.
        eased = t * t * (3.0 - 2.0 * t)
        pixels[0, row] = tuple(
            round(palette.bg_top[i] + (palette.bg_bottom[i] - palette.bg_top[i]) * eased)
            for i in range(3)
        )
    base = strip.resize((width, height), Image.Resampling.BICUBIC).convert("RGBA")
    base.alpha_composite(vignette_layer(width, height, strength=0.55))
    base.alpha_composite(dither_layer(width, height))
    return base


@lru_cache(maxsize=8)
def dither_layer(width: int, height: int) -> Image.Image:
    """A fixed, barely-there grain that keeps 8-bit gradients from banding.

    Baked into the cached backdrop, so it is paid for once per render, not once
    per frame.
    """

    noise = Image.effect_noise((width, height), 40)
    light = Image.new("RGBA", (width, height), (255, 255, 255, 0))
    light.putalpha(noise.point(lambda value: min(4, max(0, value - 136))))
    dark = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    dark.putalpha(noise.point(lambda value: min(4, max(0, 120 - value))))
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    layer.alpha_composite(light)
    layer.alpha_composite(dark)
    return layer


@lru_cache(maxsize=32)
def vignette_layer(width: int, height: int, strength: float = 1.0) -> Image.Image:
    """A transparent-centre, darker-corners RGBA overlay."""

    small_w, small_h = 64, max(2, round(64 * height / max(width, 1)))
    mask = Image.new("L", (small_w, small_h))
    pixels = mask.load()
    cx, cy = (small_w - 1) / 2.0, (small_h - 1) / 2.0
    max_r = math.hypot(cx, cy)
    for y in range(small_h):
        for x in range(small_w):
            r = math.hypot(x - cx, y - cy) / max_r
            falloff = max(0.0, r - 0.45) / 0.55
            pixels[x, y] = round(min(1.0, falloff**1.8) * 30 * strength)
    scaled = mask.resize((width, height), Image.Resampling.BICUBIC)
    layer = Image.new("RGBA", (width, height), (4, 6, 12, 0))
    layer.putalpha(scaled)
    return layer


@lru_cache(maxsize=16)
def glow_sprite(color: Color) -> Image.Image:
    """A soft radial light spot (RGBA) to be scaled and blended per scene."""

    size = 160
    sprite = Image.new("RGBA", (size, size), (color[0], color[1], color[2], 0))
    pixels = sprite.load()
    centre = (size - 1) / 2.0
    for y in range(size):
        for x in range(size):
            r = math.hypot(x - centre, y - centre) / centre
            if r >= 1.0:
                continue
            falloff = (1.0 - r) ** 2.4
            pixels[x, y] = (color[0], color[1], color[2], round(falloff * 255))
    return sprite


def paint_glow(
    frame: Image.Image,
    palette: Palette,
    *,
    centre_x: float,
    centre_y: float,
    radius: float,
    opacity: float,
) -> None:
    """Alpha-blend one soft light spot onto ``frame`` (already RGBA)."""

    if opacity <= 0.0 or radius <= 1.0:
        return
    diameter = max(2, round(radius * 2))
    sprite = glow_sprite(palette.glow).resize((diameter, diameter), Image.Resampling.BILINEAR)
    if opacity < 0.999:
        sprite = _with_opacity(sprite, opacity)
    left = round(centre_x - radius)
    top = round(centre_y - radius)
    frame.alpha_composite(sprite, dest=(max(0, left), max(0, top)), source=(max(0, -left), max(0, -top)))


def _with_opacity(layer: Image.Image, opacity: float) -> Image.Image:
    alpha = layer.getchannel("A").point(lambda value: round(value * opacity))
    copy = layer.copy()
    copy.putalpha(alpha)
    return copy


@lru_cache(maxsize=8)
def grain_layers(width: int, height: int) -> tuple[Image.Image, ...]:
    """Four fixed film-grain overlays, cycled by frame index."""

    layers = []
    for seed_offset in range(4):
        noise = Image.effect_noise((width, height), 22).convert("L")
        hi = noise.point(lambda value: max(0, value - 132) * 2)
        lo = noise.point(lambda value: max(0, 128 - value) * 2)
        layer = Image.new("RGBA", (width, height), (255, 255, 255, 0))
        layer.putalpha(hi.point(lambda value: min(11, value)))
        dark = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        dark.putalpha(lo.point(lambda value: min(14, value)))
        layer.alpha_composite(dark)
        # Offset the layer so consecutive grains are not correlated.
        if seed_offset:
            layer = _shifted(layer, seed_offset * 37, seed_offset * 53)
        layers.append(layer)
    return tuple(layers)


def _shifted(layer: Image.Image, dx: int, dy: int) -> Image.Image:
    """Wrap-shift an image (pure Pillow, no scipy)."""

    width, height = layer.size
    shifted = Image.new("RGBA", (width, height))
    shifted.paste(layer.crop((0, 0, width - dx, height - dy)), (dx, dy))
    shifted.paste(layer.crop((width - dx, 0, width, height - dy)), (0, dy))
    shifted.paste(layer.crop((0, height - dy, width - dx, height)), (dx, 0))
    shifted.paste(layer.crop((width - dx, height - dy, width, height)), (0, 0))
    return shifted


def apply_grain(frame: Image.Image, frame_index: int) -> None:
    layers = grain_layers(frame.width, frame.height)
    frame.alpha_composite(layers[frame_index % len(layers)])


@lru_cache(maxsize=16)
def shade_layer(width: int, height: int, top_alpha: int, bottom_alpha: int) -> Image.Image:
    """A cached black gradient used to keep captions legible over imagery."""

    strip = Image.new("L", (1, 96))
    pixels = strip.load()
    for row in range(96):
        t = row / 95.0
        pixels[0, row] = round(top_alpha + (bottom_alpha - top_alpha) * (t**1.35))
    mask = strip.resize((width, height), Image.Resampling.BICUBIC)
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    layer.putalpha(mask)
    return layer


@lru_cache(maxsize=16)
def cover_source(image_path: str, width: int, height: int, focus: str, overscan: float = 1.16) -> Image.Image:
    """Image resized to cover the canvas ``overscan`` times over, focus kept.

    ``focus`` picks the part that survives the crop when the source has a
    different aspect ratio: ``center``, ``top`` or ``bottom``.
    """

    with Image.open(image_path) as source:
        source = source.convert("RGB")
        target_w = round(width * overscan)
        target_h = round(height * overscan)
        scale = max(target_w / source.width, target_h / source.height)
        new_w = max(target_w, round(source.width * scale))
        new_h = max(target_h, round(source.height * scale))
        resized = source.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - target_w) // 2
    if focus == "top":
        top = 0
    elif focus == "bottom":
        top = new_h - target_h
    else:
        top = (new_h - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def ken_burns_frame(
    source: Image.Image,
    width: int,
    height: int,
    *,
    zoom: float,
    pan_x: float,
    pan_y: float,
) -> Image.Image:
    """Crop a ``zoom`` window out of the overscanned source and scale to the canvas."""

    src_w, src_h = source.size
    window_w = max(1, round(src_w / zoom))
    window_h = max(1, round(src_h / zoom))
    max_left = src_w - window_w
    max_top = src_h - window_h
    left = round(max_left * (0.5 + min(max(pan_x, -0.5), 0.5)))
    top = round(max_top * (0.5 + min(max(pan_y, -0.5), 0.5)))
    window = source.crop((left, top, left + window_w, top + window_h))
    return window.resize((width, height), Image.Resampling.BICUBIC).convert("RGBA")


def rounded_bar(
    draw: ImageDraw.ImageDraw,
    box: tuple[float, float, float, float],
    color: RGBA,
    radius: float,
) -> None:
    x0, y0, x1, y1 = (round(value) for value in box)
    if x1 <= x0 or y1 <= y0:
        return
    draw.rounded_rectangle(
        (x0, y0, x1, y1),
        radius=max(0, min(round(radius), (x1 - x0) // 2, (y1 - y0) // 2)),
        fill=color,
    )


def hairline(
    draw: ImageDraw.ImageDraw,
    y: float,
    left: float,
    right: float,
    color: RGBA,
    thickness: int = 1,
) -> None:
    draw.rectangle((round(left), round(y), round(right), round(y) + thickness - 1), fill=color)
