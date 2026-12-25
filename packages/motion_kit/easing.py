"""Easing curves for the motion engine.

Every curve is a pure function on the clamped unit interval, so a frame is a
pure function of ``(script, frame_index)``: re-rendering the same script gives
the same pixels. The curves are chosen for motion-graphics use, not for
navigation UI: entrances decelerate hard (content should arrive and settle),
exits stay short and linear-ish, and the only overshoot is a deliberate
"pop" on things that should feel physical (nodes, badges).
"""

from __future__ import annotations

import math

#: Entrance length and exit length share these so every template has the same
#: rhythm. A scene's elements enter over ~0.5–0.7s; nothing ever animates for
#: the whole scene unless it is a counter or a progress rail.
ENTER_SECONDS = 0.6
EXIT_SECONDS = 0.3


def clamp01(value: float) -> float:
    if value <= 0.0:
        return 0.0
    if value >= 1.0:
        return 1.0
    return value


def linear(p: float) -> float:
    return clamp01(p)


def ease_out_cubic(p: float) -> float:
    p = clamp01(p)
    return 1.0 - (1.0 - p) ** 3


def ease_out_quint(p: float) -> float:
    p = clamp01(p)
    return 1.0 - (1.0 - p) ** 5


def ease_out_expo(p: float) -> float:
    p = clamp01(p)
    if p >= 1.0:
        return 1.0
    return 1.0 - math.pow(2.0, -10.0 * p)


def ease_in_cubic(p: float) -> float:
    p = clamp01(p)
    return p**3


def ease_in_out_cubic(p: float) -> float:
    p = clamp01(p)
    if p < 0.5:
        return 4.0 * p**3
    return 1.0 - ((-2.0 * p + 2.0) ** 3) / 2.0


def ease_in_out_quad(p: float) -> float:
    p = clamp01(p)
    if p < 0.5:
        return 2.0 * p * p
    return 1.0 - ((-2.0 * p + 2.0) ** 2) / 2.0


def ease_out_back(p: float, overshoot: float = 1.4) -> float:
    """Overshoots past 1 before settling — for markers that should feel placed."""

    p = clamp01(p)
    c3 = overshoot + 1.0
    return 1.0 + c3 * (p - 1.0) ** 3 + overshoot * (p - 1.0) ** 2


def progress(t: float, start: float, duration: float) -> float:
    """Linear progress of an interval, clamped to 0..1."""

    if duration <= 0.0:
        return 1.0 if t >= start else 0.0
    return clamp01((t - start) / duration)


def fade_in(t: float, start: float, duration: float = 0.32) -> float:
    """Opacity for something entering at ``start`` — slightly faster than its travel."""

    return ease_out_cubic(progress(t, start, duration))


def rise(t: float, start: float, distance: float, duration: float = ENTER_SECONDS) -> float:
    """How many pixels an element has left to travel upward before it settles."""

    return (1.0 - ease_out_expo(progress(t, start, duration))) * distance


def drift(t: float, start: float, distance: float, duration: float = ENTER_SECONDS) -> float:
    """Horizontal counterpart of :func:`rise` (positive leftward travel)."""

    return (1.0 - ease_out_expo(progress(t, start, duration))) * distance


def stagger(index: int, step: float = 0.08, first: float = 0.0) -> float:
    """Delay for the ``index``-th element of a staggered group."""

    return first + max(index, 0) * step
