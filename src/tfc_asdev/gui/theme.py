"""Theme and text size: applied through FluentQt, announced to custom-painted widgets."""

from __future__ import annotations

import fluentqt
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget

TEXT_SCALES = [(0.9, "Small"), (1.0, "Default"), (1.15, "Large"), (1.3, "Larger")]
MONO_FAMILIES = ["Ubuntu Mono", "DejaVu Sans Mono", "Noto Sans Mono", "Cascadia Mono", "Consolas"]


class ThemeBus(QObject):
    changed = Signal()


_bus: ThemeBus | None = None
_probe: QWidget | None = None
_mono_family: str | None = None


def bus() -> ThemeBus:
    global _bus
    if _bus is None:
        _bus = ThemeBus()
    return _bus


def system_is_dark() -> bool:
    hints = QGuiApplication.styleHints()
    scheme = getattr(hints, "colorScheme", None)
    return bool(scheme and scheme() == Qt.ColorScheme.Dark)


def apply(theme: str, text_scale: float) -> None:
    dark = theme == "dark" or (theme == "system" and system_is_dark())
    fluentqt.set_theme(fluentqt.Theme.Dark if dark else fluentqt.Theme.Light)
    fluentqt.set_font_scale(text_scale)
    app = QApplication.instance()
    if app is not None:
        app.setFont(fluentqt.font_for_role(fluentqt.FontRole.Body))
    bus().changed.emit()


def is_dark() -> bool:
    return fluentqt.current_theme() == fluentqt.Theme.Dark


def colors() -> dict:
    global _probe
    if _probe is None:
        _probe = QWidget()
    return fluentqt.widget_theme_tokens(_probe)["colors"]


def color(token: str):
    return colors()[token]


def mono_font(px: int = 13) -> QFont:
    global _mono_family
    if _mono_family is None:
        available = set(QFontDatabase.families())
        _mono_family = next((f for f in MONO_FAMILIES if f in available), "")
    f = QFont(_mono_family) if _mono_family else QFontDatabase.systemFont(QFontDatabase.FixedFont)
    f.setStyleHint(QFont.Monospace)
    f.setPixelSize(round(px * fluentqt.font_scale()))
    return f


def scale_label(scale: float) -> str:
    return next((name for s, name in TEXT_SCALES if abs(s - scale) < 1e-6), "Default")
