"""Shell that asks ffmpeg, in the background, how a file sounds and looks."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Signal
from PySide6.QtGui import QImage

from media_player.ring import SAMPLES_PER_SECOND, decode_loudness

BIGGEST_VIDEO_BYTES = 4 * 1024**3
"""Reading the sound means reading the whole file, so huge videos are skipped."""

COVER_NAMES = ("cover", "folder", "front", "album")
COVER_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")


def _input(path: Path) -> tuple[str, ...]:
    # Local files only: a playlist-like file must not make this reach the network.
    return ("-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe,crypto,data",
            "-i", f"file:{path}")  # fmt: skip


def loudness_arguments(path: Path) -> tuple[str, ...]:
    """Return ffmpeg arguments that print a file's loudness curve.

    Args:
        path: The media file.
    """
    curve = (
        "aresample=8000,aformat=sample_fmts=fltp:channel_layouts=mono,"
        f"aeval=abs(val(0)):c=same,aresample={SAMPLES_PER_SECOND}"
    )
    return (*_input(path), "-map", "0:a:0", "-af", curve, "-f", "s16le", "pipe:1")


def cover_arguments(path: Path) -> tuple[str, ...]:
    """Return ffmpeg arguments that print the picture stored inside a song.

    Args:
        path: The media file.
    """
    return (*_input(path), "-map", "0:v:0", "-frames:v", "1",
            "-vf", "scale='min(1000,iw)':-2", "-c:v", "png", "-f", "image2pipe", "pipe:1")  # fmt: skip


def cover_beside(names: Sequence[str]) -> str | None:
    """Return the file name of an album cover in a folder, or None.

    Args:
        names: Every file name in the folder.
    """
    known = {name.casefold(): name for name in names}
    wanted = (stem + extension for stem in COVER_NAMES for extension in COVER_EXTENSIONS)
    return next((known[name] for name in wanted if name in known), None)


class Probe(QObject):
    """Looks into one file at a time; starting a new file drops the old answers."""

    loudness = Signal(object)
    """The loudness curve as a tuple of floats."""
    cover = Signal(QImage)

    def __init__(self) -> None:
        super().__init__()
        self._jobs: tuple[QProcess, ...] = ()

    def _run(self, arguments: Sequence[str], done: Callable[[bytes], None]) -> None:
        job = QProcess(self)
        job.setStandardErrorFile(QProcess.nullDevice())

        def finished() -> None:
            # Output counts even after an error: half a curve beats none.
            if job in self._jobs:
                done(bytes(job.readAllStandardOutput().data()))

        job.finished.connect(finished)
        self._jobs = (*self._jobs, job)
        job.start("ffmpeg", [*arguments])

    def stop(self) -> None:
        """Drop all running work."""
        jobs, self._jobs = self._jobs, ()
        for job in jobs:
            job.kill()
            job.waitForFinished(500)
            job.deleteLater()

    def look(self, path: Path, is_video: bool, has_cover: bool) -> None:
        """Start looking into a file.

        Args:
            path: The media file.
            is_video: Whether it has moving pictures, so no cover is needed.
            has_cover: Whether a picture is stored inside it.
        """
        self.stop()
        if not is_video or path.stat().st_size <= BIGGEST_VIDEO_BYTES:
            self._run(
                loudness_arguments(path),
                lambda raw: self.loudness.emit(decode_loudness(raw)),
            )
        if is_video:
            return
        if has_cover:
            self._run(cover_arguments(path), lambda raw: self._offer(QImage.fromData(raw)))
        elif beside := cover_beside([item.name for item in path.parent.iterdir()]):
            self._offer(QImage(str(path.parent / beside)))

    def _offer(self, image: QImage) -> None:
        if not image.isNull():
            self.cover.emit(image)
