"""PhotoCull desktop application entry point."""

from __future__ import annotations

import os
import sys

from PyQt6.QtWidgets import QApplication

from photocull.theme import DARKROOM_QSS
from photocull.ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("PhotoCull")
    app.setStyleSheet(DARKROOM_QSS)

    win = MainWindow()
    # Allow passing folder paths on command line (e.g. drag folder onto bat file)
    cli_folders = [arg for arg in sys.argv[1:] if os.path.isdir(arg)]
    if cli_folders:
        win.add_folders(cli_folders)

    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
