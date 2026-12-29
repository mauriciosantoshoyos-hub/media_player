"""Pure color rules: every file fills the window with its own color."""

from __future__ import annotations

import colorsys
import zlib
from collections.abc import Sequence
from typing import NamedTuple

READABLE_CONTRAST = 4.5
"""WCAG AA contrast for white text on the window color."""


class Rgb(NamedTuple):
    """A color with channels from 0 to 1."""

    red: float
    green: float
    blue: float


HOME = Rgb(0.83, 0.22, 0.10)
BROKEN = Rgb(0.33, 0.33, 0.35)
BLACK = Rgb(0.0, 0.0, 0.0)


def luminance(color: Rgb) -> float:
    """Return WCAG relative luminance, 0 for black and 1 for white.

    Args:
        color: The color to measure.
    """

    def linear(channel: float) -> float:
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    return (
        0.2126 * linear(color.red) + 0.7152 * linear(color.green) + 0.0722 * linear(color.blue)
    )


def contrast_with_white(color: Rgb) -> float:
    """Return how readable white is on a color, from 1 (not) to 21 (most).

    Args:
        color: The background color.
    """
    return 1.05 / (luminance(color) + 0.05)


def backdrop(hue: float, saturation: float) -> Rgb:
    """Return the brightest color of a hue that white is still readable on.

    Args:
        hue: Position on the color wheel, 0 to 1.
        saturation: 0 for grey, 1 for full color.
    """
    shades = (
        Rgb(*colorsys.hsv_to_rgb(hue, saturation, level / 100)) for level in range(92, 0, -2)
    )
    return next(
        (shade for shade in shades if contrast_with_white(shade) >= READABLE_CONTRAST), BLACK
    )


def from_name(name: str) -> Rgb:
    """Return a color that is always the same for the same file name.

    Args:
        name: The file name.
    """
    return backdrop((zlib.crc32(name.encode("utf-8", "replace")) % 360) / 360, 0.82)


def from_picture(pixels: Sequence[Rgb]) -> Rgb:
    """Return the backdrop that suits a cover picture's strongest color.

    Args:
        pixels: Pixels of the picture; a small thumbnail is enough.
    """
    hsv = [colorsys.rgb_to_hsv(*pixel) for pixel in pixels]
    weights = [saturation * saturation * value for _, saturation, value in hsv]
    if not hsv or sum(weights) / len(hsv) < 0.01:
        return backdrop(0.6, 0.08)
    slices = 24
    totals = [
        sum(weight for (hue, _, _), weight in zip(hsv, weights) if int(hue * slices) % slices == i)
        for i in range(slices)
    ]
    best = totals.index(max(totals))
    chosen = [
        (hue, saturation, weight)
        for (hue, saturation, _), weight in zip(hsv, weights)
        if int(hue * slices) % slices == best
    ]
    total = sum(weight for _, _, weight in chosen)
    hue = sum(hue * weight for hue, _, weight in chosen) / total
    saturation = sum(saturation * weight for _, saturation, weight in chosen) / total
    return backdrop(hue, max(0.35, min(0.9, saturation)))


def blend(start: Rgb, end: Rgb, amount: float) -> Rgb:
    """Return a color part of the way between two others.

    Args:
        start: The color at 0.
        end: The color at 1.
        amount: How far to go, 0 to 1.
    """
    return Rgb(*(a + (b - a) * amount for a, b in zip(start, end)))
