"""The window: one canvas that draws everything and answers the mouse and keys."""

from __future__ import annotations

import math
import os
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QProcess, QRectF, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QCloseEvent,
    QColor,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QFont,
    QFontMetricsF,
    QHelpEvent,
    QImage,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTransform,
    QWheelEvent,
)
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QFileDialog, QToolTip

from media_player import colors, glyphs, media, ring, timing, view
from media_player.colors import Rgb
from media_player.engine import Engine
from media_player.layout import Box, Layout, Target, arrange, fraction_along, target_at
from media_player.media import Kind, Queue
from media_player.probe import Probe
from media_player.view import View

RING_BARS = 120
HIDE_AFTER = 2.2
"""Seconds without mouse movement before the controls fade away."""
SEEK_EVERY = 0.06
"""Seconds between seeks while dragging, so the engine can keep up."""
KEEP_AWAKE_MS = 45_000

HINTS = {
    Target.OPEN: "Open  O",
    Target.PREVIOUS: "Previous  P",
    Target.NEXT: "Next  N",
    Target.SUBTITLES: "Subtitles  S",
    Target.MUTE: "Mute  M",
    Target.FULLSCREEN: "Full screen  F",
}


def _qcolor(color: Rgb, alpha: float = 1.0) -> QColor:
    return QColor.fromRgbF(*color, max(0.0, min(1.0, alpha)))


def _white(alpha: float = 1.0) -> QColor:
    return _qcolor(Rgb(1, 1, 1), alpha)


def _files_in(folder: Path) -> tuple[Path, ...]:
    """Return the files directly inside a folder; none when it cannot be read."""
    try:
        with os.scandir(folder) as entries:
            return tuple(folder / entry.name for entry in entries if entry.is_file())
    except OSError:
        return ()


def build_queue(paths: Sequence[Path]) -> Queue | None:
    """Return what to play for the files and folders the user gave, or None for nothing.

    Args:
        paths: Files or folders, in the order given.
    """
    full = [Path(os.path.abspath(path)) for path in paths]
    if len(full) == 1 and not full[0].is_dir():
        return media.queue_from_one(full[0], _files_in(full[0].parent))
    found = [
        item
        for path in full
        for item in (
            media.in_order([p for p in _files_in(path) if media.guess_kind(p) is not Kind.NONE])
            if path.is_dir()
            else (path,)
        )
    ]
    return media.queue_from_many(found)


def _thumbnail(image: QImage) -> tuple[Rgb, ...]:
    """Return a picture's colors from a very small copy of it."""
    small = image.scaled(24, 24, mode=Qt.TransformationMode.SmoothTransformation)
    pixels = (small.pixelColor(x, y) for y in range(small.height()) for x in range(small.width()))
    return tuple(Rgb(pixel.redF(), pixel.greenF(), pixel.blueF()) for pixel in pixels)


class Stage(QOpenGLWidget):
    """The whole app on one surface."""

    ready = Signal()
    """The screen exists, so files can be opened."""

    def __init__(self, engine: Engine, probe: Probe, settings: QSettings) -> None:
        """Create the window.

        Args:
            engine: Plays the files.
            probe: Finds the loudness curve and the cover.
            settings: Remembers volume, window size and last folder.
        """
        super().__init__()
        self._engine, self._probe, self._settings = engine, probe, settings
        self._view = View()
        self._loudness: tuple[float, ...] = ()
        self._ring_bars = ring.bars((), RING_BARS)
        self._timeline_bars: tuple[float, ...] = ()
        self._cover: QPixmap | None = None
        self._cover_color: Rgb | None = None
        self._probed: tuple[Path, Kind, bool] | None = None

        self._mouse = QPointF(-1, -1)
        self._moved_at = -math.inf
        self._drag: Target | None = None
        self._drag_fraction = 0.0
        self._sought_at = -math.inf
        self._skip_release = False
        self._dropping = False
        self._was_maximized = False

        self._color = colors.HOME
        self._controls = 0.0
        self._subtitles_up = False
        self._glyph = 1.0
        self._bars_up = 0.0
        self._disc_scale = 1.0
        self._stepped_at = time.monotonic()

        self._shapes = {
            "play": glyphs.play(),
            "pause": glyphs.pause(),
            "replay": glyphs.replay(),
            "cross": glyphs.cross(),
            Target.OPEN: glyphs.folder(),
            Target.PREVIOUS: glyphs.previous(),
            Target.NEXT: glyphs.following(),
            Target.SUBTITLES: glyphs.subtitles(),
            "speaker0": glyphs.speaker(0),
            "speaker1": glyphs.speaker(1),
            "speaker2": glyphs.speaker(2),
            "grow": glyphs.corners(True),
            "shrink": glyphs.corners(False),
        }

        self.setWindowTitle("Media Player")
        self.setMinimumSize(240, 200)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.resize(900, 640)
        geometry = settings.value("geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)

        self._clock = QTimer(self)
        self._clock.setTimerType(Qt.TimerType.PreciseTimer)
        self._clock.setInterval(16)
        self._clock.timeout.connect(self._tick)
        self._awake = QTimer(self)
        self._awake.setInterval(KEEP_AWAKE_MS)
        self._awake.timeout.connect(self._keep_awake)
        self._awake.start()

        engine.reported.connect(self._on_report)
        engine.failed.connect(self._on_failure)
        engine.frame_ready.connect(self._on_frame)
        probe.loudness.connect(self._on_loudness)
        probe.cover.connect(self._on_cover)

    # Opening files

    def open_paths(self, paths: Sequence[Path]) -> None:
        """Play files or folders.

        Args:
            paths: What the user picked, dropped or typed.
        """
        queue = build_queue(paths)
        if queue:
            self._play(queue)

    def _play(self, queue: Queue) -> None:
        if self._worth_remembering():
            self._engine.remember_position()
        self._probe.stop()
        self._probed = None
        self._on_loudness(())
        self._cover, self._cover_color = None, None
        self._bars_up = 0.0
        self._drag = None
        self._view = view.opened(self._view, queue, time.monotonic())
        path = queue.paths[queue.index]
        self.setWindowTitle(path.name)
        self._settings.setValue("folder", str(path.parent))
        self._engine.load(path)
        self._show_controls()

    def _step(self, delta: int) -> None:
        queue = media.step(self._view.queue, delta) if self._view.queue else None
        if queue:
            self._play(queue)

    def _choose(self) -> None:
        folder = str(self._settings.value("folder", str(Path.home())))
        patterns = " ".join(
            f"*.{e} *.{e.upper()}" for e in sorted(media.AUDIO_EXTENSIONS | media.VIDEO_EXTENSIONS)
        )
        names, _ = QFileDialog.getOpenFileNames(
            self,
            "Open",
            folder,
            f"Sound and video ({patterns});;Everything (*)",
            options=QFileDialog.Option.HideNameFilterDetails,
        )
        self.open_paths([Path(name) for name in names])

    def _worth_remembering(self) -> bool:
        state = self._view
        playable = state.queue is not None and not state.failed
        return playable and timing.should_remember(self._position(), state.duration)

    # Reports from the engine and the probe

    def _on_report(self, name: str, value: object) -> None:
        before = self._view
        self._view = view.reported(before, name, value, time.monotonic())
        if name == "track-list" and value:
            self._look_inside()
        if name == "eof-reached" and self._view.ended and not before.ended:
            if self._view.queue and self._view.queue.continues and self._drag is None:
                self._step(1)
        self._wake()

    def _look_inside(self) -> None:
        path = view.current_path(self._view)
        state = self._view
        wanted = (path, state.kind, state.has_cover) if path else None
        if wanted and wanted != self._probed:
            self._probed = wanted
            try:
                self._probe.look(wanted[0], state.kind is Kind.VIDEO, state.has_cover)
            except OSError:
                # The file vanished while opening; the engine reports that itself.
                pass

    def _on_failure(self) -> None:
        self._view = replace(self._view, failed=True, kind=Kind.AUDIO)
        self._probe.stop()
        self._wake()

    def _on_frame(self) -> None:
        if self._view.kind is Kind.VIDEO:
            self.update()

    def _on_loudness(self, loudness: tuple[float, ...]) -> None:
        self._loudness = loudness
        self._ring_bars = ring.bars(loudness, RING_BARS)
        self._timeline_bars = ()
        self._wake()

    def _on_cover(self, image: QImage) -> None:
        side = min(image.width(), image.height())
        square = image.copy((image.width() - side) // 2, (image.height() - side) // 2, side, side)
        self._cover = QPixmap.fromImage(square)
        self._cover_color = colors.from_picture(_thumbnail(square))
        self._wake()

    def _keep_awake(self) -> None:
        # i3 has no screen-saver service to ask, so reset the X11 idle timer.
        if self._view.kind is Kind.VIDEO and view.is_running(self._view):
            QProcess.startDetached("xset", ["s", "reset"])

    # Motion

    def _position(self) -> float:
        state = self._view
        if self._drag in (Target.RING, Target.TIMELINE):
            return self._drag_fraction * state.duration
        running = view.is_running(state)
        return timing.position_now(
            state.position, state.measured_at, time.monotonic(), state.duration, running
        )

    def _progress(self) -> float:
        duration = self._view.duration
        return max(0.0, min(1.0, self._position() / duration)) if duration > 0 else 0.0

    def _layout(self) -> Layout:
        state = self._view
        return arrange(self.width(), self.height(), state.kind, state.has_subtitles)

    def _hovered(self) -> Target | None:
        if self._drag:
            return self._drag
        found = target_at(self._layout(), self._mouse.x(), self._mouse.y())
        return found if self._mouse.x() >= 0 and self._controls > 0.05 else None

    def _show_controls(self) -> None:
        self._moved_at = time.monotonic()
        self._wake()

    def _wake(self) -> None:
        if not self._clock.isActive():
            self._stepped_at = time.monotonic()
            self._clock.start()
        self.update()

    def _tick(self) -> None:
        now = time.monotonic()
        elapsed, self._stepped_at = min(0.1, now - self._stepped_at), now
        state, hovered = self._view, self._hovered()
        running = view.is_running(state)
        recent = now - self._moved_at < HIDE_AFTER
        active = recent or self._drag is not None
        # The start screen needs no controls: the disc itself opens a file.
        controls = float(state.queue is not None and (active or not running))
        glyph = float(not running or hovered is Target.DISC)
        hover = 1.04 if hovered is Target.DISC or self._dropping else 1.0
        targets = (controls, glyph, hover, 1.0, *self._target_color())
        current = (self._controls, self._glyph, self._disc_scale, self._bars_up, *self._color)
        speeds = (12.0, 14.0, 16.0, 5.0, 6.0, 6.0, 6.0)
        moved = [timing.ease(c, t, elapsed, s) for c, t, s in zip(current, targets, speeds)]
        self._controls, self._glyph, self._disc_scale, self._bars_up = moved[:4]
        self._color = Rgb(*moved[4:])
        self._show_cursor(hovered, active or not running)
        if (controls > 0) is not self._subtitles_up:
            self._subtitles_up = controls > 0
            self._engine.raise_subtitles(self._subtitles_up)
        dancing = running and state.kind is Kind.AUDIO
        waving = state.queue is None and (recent or self._dropping)
        if not (dancing or waving or recent or tuple(moved) != targets):
            self._clock.stop()
        self.update()

    def _target_color(self) -> Rgb:
        state, path = self._view, view.current_path(self._view)
        if path is None:
            return colors.HOME
        if state.failed:
            return colors.BROKEN
        if state.kind is Kind.VIDEO:
            return colors.BLACK
        return self._cover_color or colors.from_name(path.name)

    def _show_cursor(self, hovered: Target | None, visible: bool) -> None:
        if not visible:
            shape = Qt.CursorShape.BlankCursor
        elif hovered in (None, Target.BACKDROP):
            shape = Qt.CursorShape.ArrowCursor
        else:
            shape = Qt.CursorShape.PointingHandCursor
        if self.cursor().shape() is not shape:
            self.setCursor(shape)

    # Drawing

    def initializeGL(self) -> None:
        """Connect the engine to the screen (called by Qt)."""
        self._engine.attach_screen()
        # Later, because Qt is still inside its own setup here.
        QTimer.singleShot(0, self.ready.emit)

    def paintGL(self) -> None:
        """Draw one frame (called by Qt)."""
        state, layout = self._view, self._layout()
        if state.kind is Kind.VIDEO:
            scale = self.devicePixelRatioF()
            width, height = round(self.width() * scale), round(self.height() * scale)
            self._engine.draw(self.defaultFramebufferObject(), width, height)
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        if state.kind is Kind.VIDEO:
            self._draw_shade(painter)
            self._draw_timeline(painter, layout)
            self._draw_disc(painter, layout, self._glyph, 1.0)
        else:
            painter.fillRect(self.rect(), _qcolor(self._color))
            self._draw_ring(painter, layout)
            level = 0.0
            if view.is_running(state):
                level = ring.loudness_at(self._loudness, self._position())
            self._draw_disc(painter, layout, 1.0, 1 + 0.07 * level)
        self._draw_controls(painter, layout)
        painter.end()

    def _draw_shade(self, painter: QPainter) -> None:
        """Darken the top and bottom so white controls show on any video."""
        height, reach = float(self.height()), 170.0
        for edge, inner in ((height, height - reach), (0.0, reach * 0.6)):
            shade = QLinearGradient(0, edge, 0, inner)
            shade.setColorAt(0, _qcolor(colors.BLACK, 0.75 * self._controls))
            shade.setColorAt(1, _qcolor(colors.BLACK, 0))
            top = min(edge, inner)
            painter.fillRect(QRectF(0, top, self.width(), abs(edge - inner)), shade)

    def _bar_heights(self) -> tuple[float, ...]:
        state = self._view
        if state.queue is None:
            wave = ring.idle_wave(RING_BARS, time.monotonic() % 10_000)
            lift = 1.25 if self._dropping else 1.0
            return tuple(height * lift for height in wave)
        if not view.is_running(state) or not self._loudness:
            return self._ring_bars
        extra = ring.ripple(self._loudness, self._position(), RING_BARS, self._progress())
        return tuple(min(1.12, a + 0.30 * b) for a, b in zip(self._ring_bars, extra))

    def _draw_ring(self, painter: QPainter, layout: Layout) -> None:
        inner, reach = layout.ring_inner, layout.ring_outer - layout.ring_inner
        progress = self._progress() * RING_BARS
        idle = self._view.queue is None
        painter.save()
        painter.translate(layout.center_x, layout.center_y)
        width = inner * math.tau / RING_BARS * 0.52
        for index, height in enumerate(self._bar_heights()):
            played = 1.0 if idle else max(0.0, min(1.0, progress - index))
            pen = QPen(_white(0.34 + 0.66 * played), width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            angle = (index + 0.5) / RING_BARS * math.tau
            x, y = math.sin(angle), -math.cos(angle)
            end = inner + max(0.5, reach * height * self._bars_up)
            painter.drawLine(QPointF(x * inner, y * inner), QPointF(x * end, y * end))
        painter.restore()

    def _draw_disc(self, painter: QPainter, layout: Layout, alpha: float, pulse: float) -> None:
        if alpha <= 0:
            return
        radius = layout.disc * pulse * self._disc_scale
        center = QPointF(layout.center_x, layout.center_y)
        painter.setPen(Qt.PenStyle.NoPen)
        cover = self._cover if self._view.kind is Kind.AUDIO and not self._view.failed else None
        seeking = self._ring_time()
        if cover:
            size = radius * 2 / cover.width()
            brush = QBrush(cover)
            brush.setTransform(
                QTransform.fromTranslate(center.x() - radius, center.y() - radius).scale(size, size)
            )
            painter.setBrush(brush)
            painter.drawEllipse(center, radius, radius)
            painter.setBrush(_qcolor(colors.BLACK, 0.45 * (1.0 if seeking else self._glyph)))
        else:
            painter.setBrush(_white(alpha))
        painter.drawEllipse(center, radius, radius)
        ink = _white if cover else (lambda a: _qcolor(self._color, a))
        if seeking:
            self._text(painter, center, seeking, radius * 0.44, ink(1.0))
        else:
            size = radius * 1.05
            box = Box(center.x() - size / 2, center.y() - size / 2, size, size)
            self._icon(painter, self._shapes[self._disc_shape()], box, ink(self._glyph))

    def _disc_shape(self) -> str:
        state = self._view
        if state.failed:
            return "cross"
        if state.ended:
            return "replay"
        return "pause" if view.is_running(state) else "play"

    def _ring_time(self) -> str | None:
        """Return the time under the mouse while it is on the ring."""
        if self._view.duration <= 0 or self._hovered() is not Target.RING:
            return None
        fraction = self._drag_fraction if self._drag else self._ring_fraction(self._mouse)
        return timing.format_time(fraction * self._view.duration)

    def _draw_timeline(self, painter: QPainter, layout: Layout) -> None:
        box, alpha = layout.boxes[Target.TIMELINE], self._controls
        if alpha <= 0:
            return
        count = max(1, int(box.width / 7))
        gap = box.width / count
        middle, reach = box.y + box.height / 2, box.height * 0.42
        progress = self._progress() * count
        if len(self._timeline_bars) != count:
            # Kept between frames: a film has far too many samples to add up each time.
            self._timeline_bars = ring.bars(self._loudness, count)
        for index, height in enumerate(self._timeline_bars):
            played = max(0.0, min(1.0, progress - index))
            pen = QPen(_white((0.36 + 0.64 * played) * alpha), gap * 0.55)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            x, half = box.x + (index + 0.5) * gap, max(0.3, reach * height * self._bars_up)
            painter.drawLine(QPointF(x, middle - half), QPointF(x, middle + half))
        if self._hovered() is Target.TIMELINE and self._view.duration > 0:
            fraction = self._drag_fraction if self._drag else fraction_along(box, self._mouse.x())
            x = max(box.x + 24, min(box.x + box.width - 24, box.x + fraction * box.width))
            shown = timing.format_time(fraction * self._view.duration)
            self._text(painter, QPointF(x, box.y - 12), shown, 17, _white(alpha))

    def _draw_controls(self, painter: QPainter, layout: Layout) -> None:
        state, alpha = self._view, self._controls
        if alpha <= 0 or state.queue is None:
            return
        hovered = self._hovered()
        waves = 0 if state.muted or state.volume <= 0 else 1 if state.volume < 50 else 2
        shapes: dict[Target, QPainterPath] = {
            Target.OPEN: self._shapes[Target.OPEN],
            Target.PREVIOUS: self._shapes[Target.PREVIOUS],
            Target.NEXT: self._shapes[Target.NEXT],
            Target.SUBTITLES: self._shapes[Target.SUBTITLES],
            Target.MUTE: self._shapes[f"speaker{waves}"],
            Target.FULLSCREEN: self._shapes["shrink" if self.isFullScreen() else "grow"],
        }
        off = {
            Target.PREVIOUS: media.step(state.queue, -1) is None,
            Target.NEXT: media.step(state.queue, 1) is None,
            Target.SUBTITLES: not state.subtitles_on,
        }
        for target, box in layout.boxes.items():
            if target not in shapes:
                continue
            strength = 0.35 if off.get(target, False) else 1.0
            grow = 0.70 if hovered is target and strength == 1.0 else 0.62
            inset = box.width * (1 - grow) / 2
            inner = Box(box.x + inset, box.y + inset, box.width * grow, box.height * grow)
            self._icon(painter, shapes[target], inner, _white(strength * alpha))
        if Target.VOLUME in layout.boxes:
            self._draw_volume(painter, layout.boxes[Target.VOLUME], alpha)
        if layout.clock and state.duration > 0:
            shown = " / ".join(map(timing.format_time, (self._position(), state.duration)))
            box = layout.clock
            middle = QPointF(box.x + box.width / 2, box.y + box.height / 2)
            self._text(painter, middle, shown, 15, _white(alpha))
        self._draw_title(painter, layout.title, alpha)

    def _draw_volume(self, painter: QPainter, box: Box, alpha: float) -> None:
        level = 0.0 if self._view.muted else self._view.volume / 100
        middle, end = box.y + box.height / 2, box.x + box.width
        for strength, stop in ((0.35, end), (1.0, box.x + box.width * level)):
            pen = QPen(_white(strength * alpha), 5)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            if stop > box.x:
                painter.drawLine(QPointF(box.x, middle), QPointF(stop, middle))

    def _draw_title(self, painter: QPainter, box: Box, alpha: float) -> None:
        path, layout = view.current_path(self._view), self._layout()
        ring_top = layout.center_y - layout.ring_outer
        if path is None or (layout.ring_outer > 0 and ring_top < box.y + box.height):
            return
        # Undecodable bytes in a name would make Qt's text drawing fail.
        name = path.stem.encode("utf-8", "replace").decode("utf-8")
        metrics = QFontMetricsF(self._font(16))
        shown = metrics.elidedText(name, Qt.TextElideMode.ElideMiddle, box.width)
        middle = QPointF(box.x + box.width / 2, box.y + box.height / 2)
        self._text(painter, middle, shown, 16, _white(alpha))

    def _font(self, size: float) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(max(8, round(size)))
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def _text(
        self, painter: QPainter, center: QPointF, text: str, size: float, color: QColor
    ) -> None:
        painter.setFont(self._font(size))
        painter.setPen(color)
        box = QRectF(center.x() - 2000, center.y() - 200, 4000, 400)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def _icon(self, painter: QPainter, shape: QPainterPath, box: Box, color: QColor) -> None:
        painter.save()
        painter.translate(box.x, box.y)
        painter.scale(box.width / 24, box.height / 24)
        painter.fillPath(shape, color)
        painter.restore()

    # Mouse, keys and drops

    def _ring_fraction(self, point: QPointF) -> float:
        layout = self._layout()
        return ring.fraction_at(point.x() - layout.center_x, point.y() - layout.center_y)

    def _toggle(self) -> None:
        state = self._view
        if state.queue is None:
            self._choose()
        elif state.ended or state.failed:
            self._play(state.queue)
        else:
            self._engine.pause(not state.paused)
            self._show_controls()

    def _seek_by(self, seconds: float) -> None:
        state = self._view
        if state.duration > 0:
            target = max(0.0, min(state.duration, self._position() + seconds))
            self._view = replace(state, position=target, measured_at=time.monotonic())
            self._engine.seek(target, True)
            self._show_controls()

    def _change_volume(self, amount: float) -> None:
        start = 0.0 if self._view.muted else self._view.volume
        self._engine.set_volume(start + amount)
        self._show_controls()

    def _toggle_fullscreen(self) -> None:
        if not self.isFullScreen():
            self._was_maximized = self.isMaximized()
            self.showFullScreen()
        elif self._was_maximized:
            self.showMaximized()
        else:
            self.showNormal()
        self._show_controls()

    def _press(self, target: Target) -> None:
        match target:
            case Target.OPEN:
                self._choose()
            case Target.PREVIOUS:
                self._step(-1)
            case Target.NEXT:
                self._step(1)
            case Target.SUBTITLES:
                self._engine.show_subtitles(not self._view.subtitles_on)
            case Target.MUTE:
                self._engine.set_muted(not self._view.muted)
            case Target.FULLSCREEN:
                self._toggle_fullscreen()
            case Target.DISC:
                self._toggle()
            case Target.BACKDROP if self._view.kind is Kind.VIDEO:
                self._toggle()
            case _:
                pass

    def _drag_to(self, point: QPointF, exact: bool) -> None:
        layout = self._layout()
        if self._drag is Target.VOLUME and Target.VOLUME in layout.boxes:
            self._engine.set_volume(100 * fraction_along(layout.boxes[Target.VOLUME], point.x()))
            return
        now = time.monotonic()
        if self._view.duration > 0 and (exact or now - self._sought_at > SEEK_EVERY):
            self._sought_at = now
            target = self._drag_fraction * self._view.duration
            self._view = replace(self._view, position=target, measured_at=now)
            self._engine.seek(target, exact)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Start a click or a drag (called by Qt)."""
        if event.button() is not Qt.MouseButton.LeftButton:
            return
        self._mouse = event.position()
        self._show_controls()
        layout = self._layout()
        target = target_at(layout, self._mouse.x(), self._mouse.y())
        seekable = self._view.duration > 0 and not self._view.failed
        if target is Target.RING and seekable:
            self._drag, self._drag_fraction = target, self._ring_fraction(self._mouse)
            self._drag_to(self._mouse, False)
        elif target is Target.TIMELINE and seekable:
            box = layout.boxes[target]
            self._drag, self._drag_fraction = target, fraction_along(box, self._mouse.x())
            self._drag_to(self._mouse, False)
        elif target is Target.VOLUME:
            self._drag = target
            self._drag_to(self._mouse, True)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Follow the mouse (called by Qt)."""
        if event.position() == self._mouse:
            return
        self._mouse = event.position()
        if self._drag is Target.RING:
            raw = self._ring_fraction(self._mouse)
            self._drag_fraction = ring.drag_fraction(self._drag_fraction, raw)
        elif self._drag is Target.TIMELINE:
            box = self._layout().boxes[Target.TIMELINE]
            self._drag_fraction = fraction_along(box, self._mouse.x())
        if self._drag:
            self._drag_to(self._mouse, False)
        self._show_controls()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Finish a click or a drag (called by Qt)."""
        if event.button() is not Qt.MouseButton.LeftButton:
            return
        if self._skip_release:
            self._skip_release = False
            return
        if self._drag:
            self._drag_to(event.position(), True)
            self._drag = None
            self._wake()
            return
        point = event.position()
        self._press(target_at(self._layout(), point.x(), point.y()))

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Switch full screen on a double click beside the controls (called by Qt)."""
        point = event.position()
        target = target_at(self._layout(), point.x(), point.y())
        if target is not Target.BACKDROP:
            self.mousePressEvent(event)
            return
        self._skip_release = True
        # The first click of the pair already paused or continued a video; undo that.
        self._press(Target.BACKDROP)
        self._toggle_fullscreen()

    def leaveEvent(self, event: QEvent) -> None:
        """Forget the mouse when it leaves (called by Qt)."""
        self._mouse = QPointF(-1, -1)
        self._wake()

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Change the volume (called by Qt)."""
        self._change_volume(event.angleDelta().y() / 120 * 5)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Answer the keyboard (called by Qt)."""
        big = 60.0 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 5.0
        match event.key():
            case Qt.Key.Key_Space | Qt.Key.Key_K | Qt.Key.Key_MediaPlay | Qt.Key.Key_Return:
                self._toggle()
            case Qt.Key.Key_MediaTogglePlayPause | Qt.Key.Key_MediaPause:
                self._toggle()
            case Qt.Key.Key_Left:
                self._seek_by(-big)
            case Qt.Key.Key_Right:
                self._seek_by(big)
            case Qt.Key.Key_Up:
                self._change_volume(5)
            case Qt.Key.Key_Down:
                self._change_volume(-5)
            case Qt.Key.Key_N | Qt.Key.Key_MediaNext:
                self._press(Target.NEXT)
            case Qt.Key.Key_P | Qt.Key.Key_MediaPrevious:
                self._press(Target.PREVIOUS)
            case Qt.Key.Key_O:
                self._press(Target.OPEN)
            case Qt.Key.Key_M:
                self._press(Target.MUTE)
                self._show_controls()
            case Qt.Key.Key_S:
                self._press(Target.SUBTITLES)
                self._show_controls()
            case Qt.Key.Key_F | Qt.Key.Key_F11:
                self._toggle_fullscreen()
            case Qt.Key.Key_Escape if self.isFullScreen():
                self._toggle_fullscreen()
            case Qt.Key.Key_Q:
                self.close()
            case _:
                super().keyPressEvent(event)

    def event(self, event: QEvent) -> bool:
        """Show a one-word hint when the mouse rests on an icon (called by Qt)."""
        if isinstance(event, QHelpEvent) and event.type() is QEvent.Type.ToolTip:
            QToolTip.showText(event.globalPos(), HINTS.get(self._hovered() or Target.BACKDROP, ""))
            return True
        return super().event(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        """Welcome files dragged over the window (called by Qt)."""
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()
            self._dropping = True
            self._wake()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        """Calm down when a drag leaves (called by Qt)."""
        self._dropping = False
        self._wake()

    def dropEvent(self, event: QDropEvent) -> None:
        """Play dropped files (called by Qt)."""
        self._dropping = False
        urls = event.mimeData().urls()
        event.acceptProposedAction()
        self.open_paths([Path(url.toLocalFile()) for url in urls if url.isLocalFile()])

    def closeEvent(self, event: QCloseEvent) -> None:
        """Save settings and shut the engine down (called by Qt)."""
        self._clock.stop()
        self._awake.stop()
        self._settings.setValue("volume", self._view.volume)
        if not self.isFullScreen():
            self._settings.setValue("geometry", self.saveGeometry())
        self._probe.stop()
        self._engine.close(self.makeCurrent, self._worth_remembering())
        super().closeEvent(event)
