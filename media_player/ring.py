"""Pure shape of the sound: loudness samples turned into bars around a circle."""

from __future__ import annotations

import math
from array import array
from collections.abc import Sequence

SAMPLES_PER_SECOND = 100
"""How many loudness samples describe one second of sound."""

QUIET_BAR = 0.06
"""Bar height for silence, so the ring is always a complete circle."""


def decode_loudness(raw: bytes) -> tuple[float, ...]:
    """Return loudness from 0 to 1, scaled so the loudest moment is 1.

    Args:
        raw: Signed 16-bit little-endian samples; a trailing odd byte is ignored.
    """
    samples = array("h", raw[: len(raw) // 2 * 2])
    loudest = max(samples, default=0)
    if loudest <= 0:
        return tuple(0.0 for _ in samples)
    return tuple(max(0, sample) / loudest for sample in samples)


def bars(loudness: Sequence[float], count: int) -> tuple[float, ...]:
    """Return one height from 0 to 1 per bar, covering the whole file.

    Args:
        loudness: Loudness samples of the file; empty when not known yet.
        count: How many bars to make.
    """
    if not loudness:
        return tuple(QUIET_BAR for _ in range(count))
    edges = [index * len(loudness) // count for index in range(count + 1)]
    means = [
        math.fsum(loudness[start : max(end, start + 1)]) / max(1, end - start)
        for start, end in zip(edges, edges[1:])
    ]
    # Stretch between the quietest and loudest bar: modern songs are so evenly
    # loud that plain heights would draw a flat ring.
    low, high = min(means) * 0.7, max(means)
    span = high - low
    if span <= 0:
        return tuple(QUIET_BAR for _ in means)
    return tuple(QUIET_BAR + (1 - QUIET_BAR) * (mean - low) / span for mean in means)


def loudness_at(loudness: Sequence[float], seconds: float) -> float:
    """Return the loudness at one moment, or 0 outside the file.

    Args:
        loudness: Loudness samples of the file.
        seconds: The moment to look at.
    """
    index = int(seconds * SAMPLES_PER_SECOND)
    return loudness[index] if 0 <= index < len(loudness) else 0.0


def ripple(
    loudness: Sequence[float], seconds: float, count: int, playhead: float
) -> tuple[float, ...]:
    """Return extra height per bar, as sound travels away from the playhead.

    Args:
        loudness: Loudness samples of the file.
        seconds: The current position.
        count: How many bars the ring has.
        playhead: The current position as a fraction from 0 to 1.
    """
    here = int(playhead * count)

    def extra(index: int) -> float:
        distance = min((index - here) % count, (here - index) % count)
        fade = 1 - distance / (count / 2)
        return loudness_at(loudness, seconds - distance * 0.012) * fade * fade

    return tuple(extra(index) for index in range(count))


def idle_wave(count: int, phase: float) -> tuple[float, ...]:
    """Return the resting pattern shown before any file is open.

    Args:
        count: How many bars the ring has.
        phase: Seconds of motion so far; the same phase gives the same picture.
    """
    return tuple(
        0.34
        + 0.22 * math.sin(index / count * math.tau * 6 + phase * 1.6)
        + 0.12 * math.sin(index / count * math.tau * 10 - phase * 2.3)
        for index in range(count)
    )


def fraction_at(dx: float, dy: float) -> float:
    """Return how far around the ring a point is: 0 at the top, going clockwise.

    Args:
        dx: Distance to the right of the centre.
        dy: Distance below the centre.
    """
    return (math.atan2(dx, -dy) / math.tau) % 1.0


def drag_fraction(previous: float, raw: float) -> float:
    """Return a dragged position that sticks at the ends instead of wrapping.

    Args:
        previous: The fraction before this mouse move.
        raw: The fraction under the mouse.
    """
    if previous > 0.75 and raw < 0.25:
        return 1.0
    if previous < 0.25 and raw > 0.75:
        return 0.0
    return raw
