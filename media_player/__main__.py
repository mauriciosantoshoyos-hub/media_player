"""Start the app: media-player [FILE or FOLDER ...]"""

from __future__ import annotations

import locale
import os
import signal
import sys
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtGui import QIcon, QSurfaceFormat
from PySide6.QtWidgets import QApplication

from media_player.engine import Engine
from media_player.probe import Probe
from media_player.stage import Stage


def _saved_volume(settings: QSettings) -> float:
    try:
        return max(0.0, min(100.0, float(str(settings.value("volume", 80)))))
    except ValueError:
        return 80.0


def _memory_folder() -> Path:
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state) / "media-player" / "positions"


def main(arguments: Sequence[str]) -> int:
    """Run the app until its window closes and return the exit code.

    Args:
        arguments: Files or folders to open.
    """
    surface = QSurfaceFormat()
    surface.setSamples(4)
    QSurfaceFormat.setDefaultFormat(surface)
    app = QApplication(["media-player"])
    app.setApplicationName("media-player")
    app.setDesktopFileName("media-player")
    app.setWindowIcon(QIcon.fromTheme("media-player"))
    # Qt switches to the user's number format, which libmpv refuses to start with.
    locale.setlocale(locale.LC_NUMERIC, "C")
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    settings = QSettings("media-player", "media-player")
    stage = Stage(Engine(_memory_folder(), _saved_volume(settings)), Probe(), settings)
    paths = [Path(argument) for argument in arguments]
    stage.ready.connect(lambda: stage.open_paths(paths))
    stage.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
