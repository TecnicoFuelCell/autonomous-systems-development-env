"""Render the app icon used by the app-menu entry: src/tfc_asdev/data/tfc-asdev.png.

Usage: python tools/render_icon.py   (re-run after changing the mark in gui/widgets.py)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fluentqt
from PySide6.QtWidgets import QApplication

from tfc_asdev.gui import widgets as w

OUT = Path(__file__).resolve().parents[1] / "src" / "tfc_asdev" / "data" / "tfc-asdev.png"


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    fluentqt.initialize_resources()
    pixmap = w.brand_icon(256, tile=True).pixmap(256, 256)
    if not pixmap.save(str(OUT)):
        print(f"could not write {OUT}", file=sys.stderr)
        return 1
    print(OUT)
    del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
