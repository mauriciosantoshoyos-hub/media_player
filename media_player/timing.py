"""Pure rules for time: clocks, easing and when the controls hide."""

from __future__ import annotations

import math

RESUME_MINIMUM_SECONDS = 600.0
"""Shorter files always start from the beginning."""


def format_time(seconds: float) -> str:
    """Return a time as M:SS, or H:MM:SS from one hour up.

    Args:
        seconds: The time to show; negative counts as zero.
    """
    total = max(0, int(seconds))
    hours, minutes, rest = total // 3600, total // 60 % 60, total % 60
    return f"{hours}:{minutes:02}:{rest:02}" if hours else f"{minutes}:{rest:02}"


def position_now(
    position: float, measured_at: float, now: float, duration: float, running: bool
) -> float:
    """Return the position between two reports from the engine, so motion is smooth.

    Args:
        position: The last reported position in seconds.
        measured_at: Clock time of that report.
        now: Clock time to estimate for.
        duration: Length of the file in seconds; 0 when unknown.
        running: Whether playback is moving; when False nothing is added.
    """
    # Reports stop while a file buffers, so never run far ahead of the last one.
    elapsed = min(0.5, max(0.0, now - measured_at)) if running else 0.0
    estimate = position + elapsed
    return min(estimate, duration) if duration > 0 else estimate


def ease(current: float, target: float, elapsed: float, speed: float) -> float:
    """Return a value moved smoothly toward its target.

    Args:
        current: The value now.
        target: The value to settle on.
        elapsed: Seconds since the last step.
        speed: Higher settles sooner; 10 takes roughly a third of a second.
    """
    moved = target + (current - target) * math.exp(-speed * elapsed)
    return target if abs(moved - target) < 0.002 else moved


def should_remember(position: float, duration: float) -> bool:
    """Return whether to continue from here the next time the file opens.

    Args:
        position: Where playback stopped, in seconds.
        duration: Length of the file in seconds.
    """
    long_enough = duration >= RESUME_MINIMUM_SECONDS
    return long_enough and 0.01 * duration < position < 0.95 * duration
