"""Shell around libmpv, which does the actual decoding and sound output."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import mpv
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QOpenGLContext

REPORTED = (
    "time-pos",
    "duration",
    "pause",
    "eof-reached",
    "volume",
    "mute",
    "track-list",
    "sub-visibility",
)


def _find_gl_function(_context: object, name: bytes) -> int:
    context = QOpenGLContext.currentContext()
    return int(context.getProcAddress(name)) if context else 0


class Engine(QObject):
    """Plays one file at a time. All reports arrive as signals on the GUI thread."""

    reported = Signal(str, object)
    """A property name and its new value."""
    failed = Signal()
    """The file could not be played."""
    frame_ready = Signal()
    """There is a new video frame to draw."""

    def __init__(self, memory: Path, volume: float) -> None:
        """Start the engine.

        Args:
            memory: Folder for the places to continue long files from.
            volume: Starting volume, 0 to 100.
        """
        super().__init__()
        self._player = mpv.MPV(
            vo="libmpv",
            hwdec="auto-copy-safe",
            # On Mesa's software renderer, mpv's default here often shows a black picture.
            cscale="bilinear",
            keep_open="yes",
            # At the end the file stays open and unpaused, so a seek plays on.
            keep_open_pause="no",
            audio_display="no",
            audio_fallback_to_null="yes",
            audio_client_name="Media Player",
            volume=volume,
            volume_max=100,
            ytdl=False,
            load_scripts=False,
            osd_level=0,
            sub_auto="fuzzy",
            watch_later_dir=str(memory),
            watch_later_options="start",
        )
        # libmpv crashes when used after it shut down, and late events can still ask.
        self._open = True
        self._renderer: mpv.MpvRenderContext | None = None
        # mpv keeps only a raw pointer to this, so it has to stay referenced here.
        self._gl_lookup = mpv.MpvGlGetProcAddressFn(_find_gl_function)
        for name in REPORTED:
            self._player.observe_property(name, self.reported.emit)
        self._player.event_callback("end-file")(self._file_ended)

    def _file_ended(self, event: mpv.MpvEvent) -> None:
        if event.data.reason == mpv.MpvEventEndFile.ERROR:
            self.failed.emit()

    def _ask(self, *command: str | bytes) -> None:
        """Send a command without waiting.

        Waiting could deadlock: mpv may itself be waiting for the GUI thread to draw.
        A command can fail while a file is opening; there is nothing to undo then.
        """
        if self._open:
            self._player.command_async(*command)

    def _set(self, name: str, value: str) -> None:
        self._ask("set", name, value)

    def _switch(self, name: str, on: bool) -> None:
        self._set(name, "yes" if on else "no")

    def attach_screen(self) -> None:
        """Prepare drawing. Call once, with the OpenGL context current."""
        self._renderer = mpv.MpvRenderContext(
            self._player, "opengl", opengl_init_params={"get_proc_address": self._gl_lookup}
        )
        self._renderer.update_cb = self.frame_ready.emit

    def draw(self, framebuffer: int, width: int, height: int) -> None:
        """Draw the current video frame.

        Args:
            framebuffer: OpenGL id of the surface to draw on.
            width: Surface width in device pixels.
            height: Surface height in device pixels.
        """
        if self._renderer:
            self._renderer.render(
                flip_y=True,
                opengl_fbo={"w": width, "h": height, "fbo": framebuffer},
                # Waiting here would freeze the controls.
                block_for_target_time=False,
            )

    def load(self, path: Path) -> None:
        """Open a file and start playing it.

        Args:
            path: An absolute path.
        """
        self._switch("pause", False)
        # Bytes, because Linux file names are not always valid UTF-8.
        self._ask("loadfile", os.fsencode(path))

    def pause(self, paused: bool) -> None:
        """Pause or continue.

        Args:
            paused: True to pause.
        """
        self._switch("pause", paused)

    def seek(self, seconds: float, exact: bool) -> None:
        """Jump to a position.

        Args:
            seconds: The position from the start of the file.
            exact: False is faster but may land a little off; use it while dragging.
        """
        mode = "absolute+exact" if exact else "absolute+keyframes"
        self._ask("seek", f"{seconds:.3f}", mode)

    def set_volume(self, volume: float) -> None:
        """Set the volume and unmute.

        Args:
            volume: 0 to 100.
        """
        self._switch("mute", False)
        self._set("volume", f"{max(0.0, min(100.0, volume)):.1f}")

    def set_muted(self, muted: bool) -> None:
        """Silence or restore the sound.

        Args:
            muted: True for silence.
        """
        self._switch("mute", muted)

    def show_subtitles(self, visible: bool) -> None:
        """Show or hide subtitles.

        Args:
            visible: True to show them.
        """
        self._switch("sub-visibility", visible)

    def raise_subtitles(self, controls_shown: bool) -> None:
        """Move subtitles out of the way of the controls.

        Args:
            controls_shown: True while controls cover the bottom of the picture.
        """
        self._set("sub-pos", "78" if controls_shown else "100")

    def remember_position(self) -> None:
        """Continue from here the next time this file is opened."""
        self._ask("write-watch-later-config")

    def close(self, make_current: Callable[[], None], remember: bool) -> None:
        """Stop everything. The engine cannot be used afterwards.

        Args:
            make_current: Makes the OpenGL context current; mpv frees textures in it.
            remember: Whether to continue from here the next time this file is opened.
        """
        if self._renderer:
            make_current()
            self._renderer.update_cb = None
            self._renderer.free()
            self._renderer = None
        if remember:
            # Drawing has ended, so waiting for the file to be written is safe here.
            self._player.command("write-watch-later-config")
        self._open = False
        self._player.terminate()
