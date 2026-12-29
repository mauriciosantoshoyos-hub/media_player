"""The icons, drawn as shapes on a 24 by 24 grid. No words, no image files."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainterPath, QPainterPathStroker, QPolygonF


def _stroke(path: QPainterPath, width: float) -> QPainterPath:
    pen = QPainterPathStroker()
    pen.setWidth(width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen.createStroke(path).simplified()


def _line(points: Sequence[tuple[float, float]], width: float) -> QPainterPath:
    path = QPainterPath(QPointF(*points[0]))
    for point in points[1:]:
        path.lineTo(QPointF(*point))
    return _stroke(path, width)


def _solid(points: Sequence[tuple[float, float]], rounding: float) -> QPainterPath:
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(*point) for point in points]))
    path.closeSubpath()
    return path.united(_stroke(path, rounding)).simplified()


def _arc(x: float, y: float, radius: float, start: float, sweep: float) -> QPainterPath:
    box = QRectF(x - radius, y - radius, radius * 2, radius * 2)
    path = QPainterPath()
    path.arcMoveTo(box, start)
    path.arcTo(box, start, sweep)
    return path


def _join(*parts: QPainterPath) -> QPainterPath:
    whole = QPainterPath()
    for part in parts:
        whole = whole.united(part)
    return whole


def play() -> QPainterPath:
    """Return a triangle, nudged right so it looks centred in a circle."""
    return _solid([(8.2, 5.4), (19.2, 12), (8.2, 18.6)], 2.4)


def pause() -> QPainterPath:
    """Return two upright bars."""
    return _join(_line([(8.2, 6), (8.2, 18)], 4), _line([(15.8, 6), (15.8, 18)], 4))


def replay() -> QPainterPath:
    """Return a circular arrow."""
    return _join(
        _stroke(_arc(12, 12.6, 7, 60, -300), 2.6), _solid([(11.6, 2.6), (11.6, 8.8), (16, 5.7)], 1)
    )


def cross() -> QPainterPath:
    """Return an X, for a file that cannot be played."""
    return _join(_line([(6.5, 6.5), (17.5, 17.5)], 3.2), _line([(17.5, 6.5), (6.5, 17.5)], 3.2))


def folder() -> QPainterPath:
    """Return a folder."""
    return _solid([(4, 6), (9.4, 6), (11.4, 8.4), (20, 8.4), (20, 18), (4, 18)], 2)


def previous() -> QPainterPath:
    """Return a bar and a triangle pointing left."""
    return _join(_solid([(18, 6.5), (9.4, 12), (18, 17.5)], 2), _line([(5.6, 6.4), (5.6, 17.6)], 2.4))


def following() -> QPainterPath:
    """Return a triangle pointing right and a bar."""
    return _join(_solid([(6, 6.5), (14.6, 12), (6, 17.5)], 2), _line([(18.4, 6.4), (18.4, 17.6)], 2.4))


def speaker(waves: int) -> QPainterPath:
    """Return a speaker.

    Args:
        waves: How many sound waves leave it, 0 to 2; 0 adds an X for silence.
    """
    body = _solid([(3.6, 9.8), (6.6, 9.8), (10.8, 6), (10.8, 18), (6.6, 14.2), (3.6, 14.2)], 1.6)
    if waves == 0:
        silent = (_line([(15.4, 9.4), (20.6, 14.6)], 2), _line([(20.6, 9.4), (15.4, 14.6)], 2))
        return _join(body, *silent)
    arcs = [_stroke(_arc(12, 12, radius, -42, 84), 2) for radius in (4.2, 8.2)[:waves]]
    return _join(body, *arcs)


def corners(outward: bool) -> QPainterPath:
    """Return four corners.

    Args:
        outward: True for "fill the screen", False for "back to a window".
    """
    far, near = (5.0, 9.6) if outward else (9.2, 4.6)
    corner = ((near, far), (far, far), (far, near))
    return _join(
        *(
            _line([(abs(right - x), abs(bottom - y)) for x, y in corner], 2.4)
            for right in (0, 24)
            for bottom in (0, 24)
        )
    )


def subtitles() -> QPainterPath:
    """Return a screen with two lines of text cut out of it."""
    screen = _solid([(4, 6.4), (20, 6.4), (20, 17.6), (4, 17.6)], 2.4)
    lines = _join(
        _line([(6.6, 11.6), (10.4, 11.6)], 1.8),
        _line([(13.6, 11.6), (17.4, 11.6)], 1.8),
        _line([(6.6, 15.2), (13.4, 15.2)], 1.8),
        _line([(16.6, 15.2), (17.4, 15.2)], 1.8),
    )
    return screen.subtracted(lines)
