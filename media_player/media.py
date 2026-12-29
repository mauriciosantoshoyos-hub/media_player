"""Pure rules for which files are media and what plays next."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path


class Kind(Enum):
    """What the screen should show for a file."""

    NONE = "none"
    AUDIO = "audio"
    VIDEO = "video"


AUDIO_EXTENSIONS = frozenset(
    "aac ac3 aif aiff alac amr ape au caf dsf dts flac gsm m4a m4b mka mp2 mp3 mpc "
    "oga ogg opus ra spx tak tta voc w64 wav wma wv".split()
)
VIDEO_EXTENSIONS = frozenset(
    "3g2 3gp asf avi divx dv f4v flv gif m2ts m2v m4v mjpeg mkv mov mp4 mpeg mpg "
    "mts mxf nut ogm ogv rm rmvb ts vob webm wmv y4m".split()
)


@dataclass(frozen=True, slots=True)
class Queue:
    """The files Previous and Next move through."""

    paths: tuple[Path, ...]
    index: int
    continues: bool
    """Whether the next file starts by itself when one ends."""


@dataclass(frozen=True, slots=True)
class Tracks:
    """What the engine found inside a file."""

    kind: Kind
    has_cover: bool
    has_subtitles: bool


def guess_kind(path: Path) -> Kind:
    """Return the kind a file name suggests, or NONE when the name says nothing.

    Args:
        path: The file; only its extension is looked at.
    """
    extension = path.suffix.lower().lstrip(".")
    if extension in AUDIO_EXTENSIONS:
        return Kind.AUDIO
    if extension in VIDEO_EXTENSIONS:
        return Kind.VIDEO
    return Kind.NONE


def natural_key(name: str) -> tuple[tuple[int, int, str], ...]:
    """Return a sort key that puts "2.mp3" before "10.mp3".

    Args:
        name: The file name to order by.
    """
    return tuple(
        (0, int(part), "") if part.isdecimal() else (1, 0, part)
        for part in re.split(r"(\d+)", name.casefold())
        if part
    )


def in_order(paths: Sequence[Path]) -> tuple[Path, ...]:
    """Return the paths sorted by file name the way a person would.

    Args:
        paths: Files in any order.
    """
    return tuple(sorted(paths, key=lambda path: natural_key(path.name)))


def queue_from_one(opened: Path, neighbours: Sequence[Path]) -> Queue:
    """Return a queue of the opened file plus the same kind of files beside it.

    Songs continue into the next one, like an album. Videos stop at the end.

    Args:
        opened: The file the user picked; it is always in the queue.
        neighbours: Every file in the same folder, in any order.
    """
    kind = guess_kind(opened)
    if kind is Kind.NONE:
        return Queue((opened,), 0, False)
    alike = {path for path in neighbours if guess_kind(path) is kind}
    paths = in_order(tuple(alike | {opened}))
    return Queue(paths, paths.index(opened), kind is Kind.AUDIO)


def queue_from_many(paths: Sequence[Path]) -> Queue | None:
    """Return a queue of exactly the files the user picked, or None for no files.

    Args:
        paths: The picked files, already in playing order.
    """
    return Queue(tuple(paths), 0, True) if paths else None


def step(queue: Queue, delta: int) -> Queue | None:
    """Return the queue moved to another file, or None when there is none there.

    Args:
        queue: The current queue.
        delta: How many files to move; negative goes back.
    """
    index = queue.index + delta
    return replace(queue, index=index) if 0 <= index < len(queue.paths) else None


def read_tracks(tracks: Sequence[Mapping[str, object]]) -> Tracks:
    """Return what a file contains, from mpv's track list.

    Args:
        tracks: mpv's "track-list" property; empty while a file is loading.
    """
    videos = [track for track in tracks if track.get("type") == "video"]
    moving = any(not track.get("albumart") for track in videos)
    sound = any(track.get("type") == "audio" for track in tracks)
    kind = Kind.VIDEO if moving else Kind.AUDIO if sound else Kind.NONE
    return Tracks(
        kind=kind,
        has_cover=any(bool(track.get("albumart")) for track in videos),
        has_subtitles=any(track.get("type") == "sub" for track in tracks),
    )
