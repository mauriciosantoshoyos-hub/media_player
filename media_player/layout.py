"""Pure layout: where everything sits, and what is under the mouse."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import NamedTuple

from media_player.media import Kind


class Target(Enum):
    """Something on screen that can be clicked."""

    DISC = "disc"
    RING = "ring"
    TIMELINE = "timeline"
    OPEN = "open"
    PREVIOUS = "previous"
    NEXT = "next"
    SUBTITLES = "subtitles"
    MUTE = "mute"
    VOLUME = "volume"
    FULLSCREEN = "fullscreen"
    BACKDROP = "backdrop"


class Box(NamedTuple):
    """A rectangle in window pixels."""

    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True, slots=True)
class Layout:
    """Positions of everything for one window size."""

    center_x: float
    center_y: float
    ring_outer: float
    ring_inner: float
    disc: float
    boxes: Mapping[Target, Box]
    """Only the controls that fit and make sense right now."""
    clock: Box | None
    title: Box


BUTTON = 52.0
EDGE = 14.0
CLOCK = 132.0
SLIDER = 92.0
ROW = BUTTON + EDGE


def _row(width: float, y: float, subtitles: bool) -> tuple[dict[Target, Box], Box | None]:
    """Return the bottom row, dropping the least important controls when narrow."""
    right = 2 + int(subtitles)
    clock_fits = width / 2 >= CLOCK / 2 + BUTTON + right * BUTTON + EDGE
    slider_fits = width / 2 >= CLOCK / 2 + BUTTON + right * BUTTON + SLIDER + 2 * EDGE
    half = CLOCK / 2 if clock_fits else 0.0
    middle = width / 2
    full_x = width - EDGE - BUTTON
    slider_x = full_x - SLIDER - EDGE / 2
    mute_x = (slider_x if slider_fits else full_x) - BUTTON
    boxes = {
        Target.OPEN: Box(EDGE, y, BUTTON, BUTTON),
        Target.PREVIOUS: Box(middle - half - BUTTON, y, BUTTON, BUTTON),
        Target.NEXT: Box(middle + half, y, BUTTON, BUTTON),
        Target.FULLSCREEN: Box(full_x, y, BUTTON, BUTTON),
    }
    if width >= 330:
        boxes[Target.MUTE] = Box(mute_x, y, BUTTON, BUTTON)
    if slider_fits:
        boxes[Target.VOLUME] = Box(slider_x, y, SLIDER, BUTTON)
    if subtitles and width >= 430:
        boxes[Target.SUBTITLES] = Box(mute_x - BUTTON, y, BUTTON, BUTTON)
    clock = Box(middle - CLOCK / 2, y, CLOCK, BUTTON) if clock_fits else None
    return boxes, clock


def arrange(width: float, height: float, kind: Kind, subtitles: bool) -> Layout:
    """Return where everything goes for a window size.

    Args:
        width: Window width in pixels.
        height: Window height in pixels.
        kind: What is open; NONE is the empty start screen.
        subtitles: Whether the file has subtitles to switch.
    """
    title = Box(EDGE * 2, EDGE, max(0.0, width - EDGE * 4), 36)
    center = (width / 2, height / 2)
    if kind is Kind.VIDEO:
        boxes, clock = _row(width, height - ROW, subtitles)
        boxes[Target.TIMELINE] = Box(EDGE * 2, height - ROW - 44, max(1.0, width - EDGE * 4), 40)
        disc = max(28.0, min(64.0, min(width, height) * 0.13))
        return Layout(*center, 0.0, 0.0, disc, boxes, clock, title)
    roomy = height >= 260 and kind is Kind.AUDIO
    margin = ROW + 10 if roomy else 18.0
    outer = max(24.0, min(width / 2 - 18, height / 2 - margin))
    boxes, clock = _row(width, height - ROW, subtitles) if roomy else ({}, None)
    return Layout(*center, outer, outer * 0.70, outer * 0.60, boxes, clock, title)


def inside(box: Box, x: float, y: float) -> bool:
    """Return whether a point is in a rectangle.

    Args:
        box: The rectangle.
        x: Pixels from the left of the window.
        y: Pixels from the top of the window.
    """
    return box.x <= x < box.x + box.width and box.y <= y < box.y + box.height


def target_at(layout: Layout, x: float, y: float) -> Target:
    """Return what is under a point; BACKDROP when nothing else is.

    Args:
        layout: The current layout.
        x: Pixels from the left of the window.
        y: Pixels from the top of the window.
    """
    for target, box in layout.boxes.items():
        if inside(box, x, y):
            return target
    distance = math.hypot(x - layout.center_x, y - layout.center_y)
    if distance <= layout.disc:
        return Target.DISC
    if layout.ring_inner * 0.95 <= distance <= layout.ring_outer * 1.06:
        return Target.RING
    return Target.BACKDROP


def fraction_along(box: Box, x: float) -> float:
    """Return how far along a horizontal slider a point is, 0 to 1.

    Args:
        box: The slider.
        x: Pixels from the left of the window.
    """
    return max(0.0, min(1.0, (x - box.x) / box.width))
