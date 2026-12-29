"""Pure screen state, and how each engine report changes it."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from media_player.media import Kind, Queue, guess_kind, read_tracks


@dataclass(frozen=True, slots=True)
class View:
    """Everything the screen shows, apart from pictures and motion."""

    queue: Queue | None = None
    kind: Kind = Kind.NONE
    failed: bool = False
    paused: bool = False
    ended: bool = False
    position: float = 0.0
    measured_at: float = 0.0
    """Clock time at which position was true."""
    duration: float = 0.0
    """Length in seconds; 0 when unknown."""
    volume: float = 100.0
    muted: bool = False
    has_cover: bool = False
    has_subtitles: bool = False
    subtitles_on: bool = True


def current_path(view: View) -> Path | None:
    """Return the open file, or None on the start screen.

    Args:
        view: The current screen state.
    """
    return view.queue.paths[view.queue.index] if view.queue else None


def is_running(view: View) -> bool:
    """Return whether something is playing right now.

    Args:
        view: The current screen state.
    """
    return view.queue is not None and not (view.paused or view.ended or view.failed)


def opened(view: View, queue: Queue, now: float) -> View:
    """Return the state right after asking the engine for a file.

    Args:
        view: The state before.
        queue: The queue, already pointing at the new file.
        now: Clock time.
    """
    guess = guess_kind(queue.paths[queue.index])
    return View(
        queue=queue,
        # An unknown extension looks like sound until the engine has looked inside.
        kind=Kind.AUDIO if guess is Kind.NONE else guess,
        measured_at=now,
        volume=view.volume,
        muted=view.muted,
    )


def _number(value: object) -> float:
    return float(value) if isinstance(value, (int, float)) else 0.0


def _track_maps(value: object) -> Sequence[Mapping[str, object]]:
    items = value if isinstance(value, list) else []
    return [item for item in items if isinstance(item, dict)]


def reported(view: View, name: str, value: object, now: float) -> View:
    """Return the state after the engine reports a property.

    Args:
        view: The state before.
        name: The mpv property that changed.
        value: Its new value; None while the engine has none.
        now: Clock time of the report.
    """
    match name:
        case "time-pos" if value is not None:
            return replace(view, position=_number(value), measured_at=now)
        case "duration" if value is not None:
            return replace(view, duration=_number(value))
        case "pause":
            return replace(view, paused=bool(value), measured_at=now)
        case "eof-reached":
            return replace(view, ended=bool(value))
        case "volume" if value is not None:
            return replace(view, volume=_number(value))
        case "mute":
            return replace(view, muted=bool(value))
        case "sub-visibility":
            return replace(view, subtitles_on=bool(value))
        case "track-list":
            tracks = read_tracks(_track_maps(value))
            if tracks.kind is Kind.NONE:
                return view
            return replace(
                view,
                kind=tracks.kind,
                has_cover=tracks.has_cover,
                has_subtitles=tracks.has_subtitles,
            )
        case _:
            return view
