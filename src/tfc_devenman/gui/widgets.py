"""Reusable building blocks. Colors come from theme tokens; sizes follow the text size."""

from __future__ import annotations

from typing import Callable, Iterable

import fluentqt
from fluentqt import FontRole
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (QHBoxLayout, QLayout, QPlainTextEdit, QSizePolicy, QVBoxLayout, QWidget)

from tfc_devenman.gui import theme
from tfc_devenman.gui.icons import STATUS, glyph

SECONDARY = fluentqt.Label.TextColorRole.Secondary
TERTIARY = fluentqt.Label.TextColorRole.Tertiary
CRITICAL = fluentqt.Label.TextColorRole.Critical
ACCENT_TEXT = fluentqt.Label.TextColorRole.Accent
ACCENT = fluentqt.Button.ButtonStyle.Accent
SUBTLE = fluentqt.Button.ButtonStyle.Subtle
STANDARD = fluentqt.Button.ButtonStyle.Standard
PAGE_MAX_WIDTH = 880


# --------------------------------------------------------------------------
# Layout and text helpers
# --------------------------------------------------------------------------

def _fill(layout: QLayout, items: Iterable) -> QLayout:
    for item in items:
        if item == "stretch":
            layout.addStretch(1)
        elif isinstance(item, int):
            layout.addSpacing(item)
        elif isinstance(item, QLayout):
            layout.addLayout(item)
        elif item is not None:
            layout.addWidget(item)
    return layout


def hbox(*items, spacing: int = 8, margins=(0, 0, 0, 0)) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    return _fill(lay, items)


def vbox(*items, spacing: int = 8, margins=(0, 0, 0, 0)) -> QVBoxLayout:
    lay = QVBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    return _fill(lay, items)


def label(text: str = "", role=FontRole.Body, color=None, wrap: bool = False, elide=None) -> fluentqt.Label:
    w = fluentqt.Label(text)
    w.setFluentTypography(role)
    if color is not None:
        w.setTextColorRole(color)
    if wrap:
        w.setWordWrap(True)
    if elide is not None:
        w.setTextElideMode(elide)
        w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        w.setMinimumWidth(40)
    return w


def mono_label(text: str = "", px: int = 13, elide=Qt.ElideMiddle) -> fluentqt.Label:
    w = label(text, elide=elide)
    w.setFont(theme.mono_font(px))
    theme.bus().changed.connect(lambda: w.setFont(theme.mono_font(px)))
    return w


def set_tip(widget: QWidget, text: str) -> QWidget:
    widget.setToolTip(text)
    return widget


def widget_of(layout: QLayout) -> QWidget:
    w = QWidget()
    w.setLayout(layout)
    return w


# --------------------------------------------------------------------------
# Icons, buttons, status
# --------------------------------------------------------------------------

class Icon(fluentqt.FontIcon):
    """Fluent icon; optional color token re-applied when the theme changes."""

    def __init__(self, name: str, size: int = 20, token: str | None = None, parent=None):
        super().__init__(glyph(name), parent, iconSize=size)
        self._token = token
        self.setFixedSize(size + 4, size + 4)
        self._recolor()
        if token:
            theme.bus().changed.connect(self._recolor)

    def set_token(self, token: str | None) -> None:
        self._token = token
        self._recolor()

    def set_name(self, name: str) -> None:
        self.setGlyph(glyph(name))

    def _recolor(self) -> None:
        if self._token:
            self.setColor(theme.color(self._token))


class HoverRow(QWidget):
    """List row with a faint hover highlight; its details appear in a Fluent tooltip on hover."""

    def __init__(self, details: str = "", parent=None):
        super().__init__(parent)
        self._hover = False
        self._tip = None
        self.setAttribute(Qt.WA_Hover, True)
        theme.bus().changed.connect(self.update)
        if details:
            self.set_details(details)

    def set_details(self, text: str) -> None:
        self._tip = fluentqt.ToolTip.attach(self, text)
        self.setAccessibleDescription(text)

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        if self._hover:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color("subtleTertiary"))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(4, 1, -4, -1), 4, 4)


class StatusIcon(QWidget):
    """Status slot: done / warning / failed / blocked / waiting / info, or a ring while running."""

    def __init__(self, status: str = "waiting", size: int = 20, parent=None):
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size + 4, size + 4)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self._icon = Icon("circle", size)
        self._ring = fluentqt.ProgressRing(isActive=True, isIndeterminate=True)
        self._ring.setRingSize(fluentqt.ProgressRing.ProgressRingSize.Small)
        self._ring.setFixedSize(size + 4, size + 4)
        lay.addWidget(self._icon)
        lay.addWidget(self._ring)
        self.status = ""
        self.set_status(status)

    def set_status(self, status: str) -> None:
        self.status = status
        running = status == "running"
        self._ring.setVisible(running)
        self._ring.setIsActive(running)
        self._icon.setVisible(not running)
        if not running:
            name, token = STATUS.get(status, STATUS["waiting"])
            self._icon.setGlyph(f"ic_fluent_{name}_20_regular")
            self._icon.set_token(token)
        self.setAccessibleName(status)


class CountChip(QWidget):
    def __init__(self, status: str, count: int, parent=None):
        super().__init__(parent)
        self.setLayout(hbox(StatusIcon(status, 16), label(str(count), FontRole.Caption, SECONDARY), spacing=2))
        self.setToolTip(f"{count} {status}")


def button(text: str, icon: str | None = None, style=None, enabled: bool = True,
           on_click: Callable | None = None) -> fluentqt.Button:
    b = fluentqt.Button(text)
    if style is not None:
        b.setFluentStyle(style)
    if icon:
        b.setIconGlyph(glyph(icon), 16)
        b.setFluentLayout(fluentqt.Button.ButtonLayout.IconBefore)
    b.setEnabled(enabled)
    if on_click:
        b.clicked.connect(lambda *_: on_click())
    return b


def icon_button(icon: str, tooltip: str, on_click: Callable | None = None) -> fluentqt.Button:
    b = fluentqt.Button("")
    b.setFluentStyle(SUBTLE)
    b.setIconGlyph(glyph(icon), 16)
    b.setFluentLayout(fluentqt.Button.ButtonLayout.IconOnly)
    b.setToolTip(tooltip)
    b.setAccessibleName(tooltip)
    b.setFixedSize(32, 32)
    if on_click:
        b.clicked.connect(lambda *_: on_click())
    return b


class FillBar(fluentqt.ProgressBar):
    """ProgressBar whose bar fills the available width."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(80)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setBarWidth(self.width())


class InlineError(QWidget):
    """Field/row-level message under the affected row: status icon (critical by default) + caption."""

    def __init__(self, indent: int = 0, parent=None, status: str = "failed"):
        super().__init__(parent)
        self._label = label("", FontRole.Caption, SECONDARY, wrap=True)
        lay = hbox(indent, StatusIcon(status, 16), spacing=6)
        lay.addWidget(self._label, 1)
        self.setLayout(lay)
        self.setVisible(False)

    def set_text(self, text: str | None) -> None:
        self._label.setText(text or "")
        self.setVisible(bool(text))


def info_bar(severity, title: str, message: str = "", action: QWidget | None = None,
             single_line: bool = True) -> fluentqt.InfoBar:
    """single_line=False: the message wraps (and keeps line breaks), for lists that do not fit one line."""
    bar = fluentqt.InfoBar(title=title, message=message, severity=severity, isClosable=False, isOpen=True)
    bar.setSingleLine(single_line)
    bar.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    bar.setPreferredWidth(10000)
    if action is not None:
        bar.setActionWidget(action)
    return bar


SEV_INFO = fluentqt.InfoBar.InfoBarSeverity.Informational
SEV_SUCCESS = fluentqt.InfoBar.InfoBarSeverity.Success
SEV_WARNING = fluentqt.InfoBar.InfoBarSeverity.Warning
SEV_ERROR = fluentqt.InfoBar.InfoBarSeverity.Error


# --------------------------------------------------------------------------
# Cards and rows
# --------------------------------------------------------------------------

class SettingRow(fluentqt.Card):
    """Icon, title, control on the right; inline error underneath."""

    def __init__(self, icon: str, title: str, control: QWidget | None = None, tooltip: str = "", parent=None):
        super().__init__(parent)
        self.title = label(title)
        if tooltip:
            self.title.setToolTip(tooltip)
        top = hbox(Icon(icon, 20), 6, self.title, "stretch", spacing=8)
        self.controls = top
        if control is not None:
            top.addWidget(control)
        self.error = InlineError(34)
        self.setLayout(vbox(top, self.error, spacing=4, margins=(16, 12, 16, 12)))

    def add_control(self, widget: QWidget) -> None:
        self.controls.addWidget(widget)

    def set_error(self, text: str | None) -> None:
        self.error.set_text(text)


class GroupCard(fluentqt.Card):
    """Collapsible group: icon, name, status counts, chevron; rows inside."""

    toggled = Signal(bool)

    def __init__(self, icon: str, title: str, parent=None):
        super().__init__(parent)
        self._expanded = True
        self._chips = hbox(spacing=12)
        self._chevron = Icon("chevron_up", 16, "textSecondary")
        self._header = QWidget()
        self._header.setCursor(Qt.PointingHandCursor)
        self._header.setLayout(hbox(Icon(icon, 20), 4, label(title, FontRole.BodyStrong), "stretch",
                                    self._chips, 8, self._chevron, spacing=8, margins=(16, 12, 16, 12)))
        self._header.mousePressEvent = lambda e: self.set_expanded(not self._expanded, user=True)
        self.body = QWidget()
        self.rows = QVBoxLayout(self.body)
        self.rows.setContentsMargins(0, 0, 0, 8)
        self.rows.setSpacing(0)
        self._divider = fluentqt.Divider(Qt.Horizontal)
        self.setLayout(vbox(self._header, self._divider, self.body, spacing=0))
        self.user_toggled = False

    def set_counts(self, counts: dict[str, int]) -> None:
        while self._chips.count():
            item = self._chips.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for status in ("done", "warning", "failed", "blocked", "waiting"):
            if counts.get(status):
                self._chips.addWidget(CountChip(status, counts[status]))

    def set_expanded(self, expanded: bool, user: bool = False) -> None:
        self._expanded = expanded
        if user:
            self.user_toggled = True
        self.body.setVisible(expanded)
        self._divider.setVisible(expanded)
        self._chevron.setGlyph(glyph("chevron_up" if expanded else "chevron_down"))
        self.toggled.emit(expanded)

    def clear_rows(self) -> None:
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item.widget():
                item.widget().deleteLater()


class ElidedRow(QWidget):
    """Plain row inside a group: status, title, optional trailing widgets."""

    def __init__(self, status: str, title: str, tooltip: str = "", parent=None):
        super().__init__(parent)
        self.status = StatusIcon(status, 16)
        self.title = label(title)
        self.caption = label("", FontRole.Caption, SECONDARY, elide=Qt.ElideRight)
        self.caption.setVisible(False)
        self.trailing = hbox(spacing=8)
        self.setToolTip(tooltip)
        text = vbox(self.title, self.caption, spacing=0)
        lay = hbox(self.status, spacing=12, margins=(48, 6, 16, 6))
        lay.addLayout(text, 1)
        lay.addLayout(self.trailing)
        self.setLayout(lay)

    def set_caption(self, text: str | None) -> None:
        self.caption.setText(text or "")
        self.caption.setVisible(bool(text))


# --------------------------------------------------------------------------
# Output log and build steps
# --------------------------------------------------------------------------

class _LogHighlighter(QSyntaxHighlighter):
    def highlightBlock(self, text: str) -> None:
        c = theme.colors()
        fmt = QTextCharFormat()
        if "ERROR" in text or text.startswith("fatal:"):
            fmt.setForeground(c["systemCritical"])
        elif text.endswith("CACHED") or " DONE " in text:
            fmt.setForeground(c["textSecondary"])
        elif text.startswith("#") and "] " in text and "/" in text.split("]")[0]:
            fmt.setForeground(c["textAccentPrimary"])
        else:
            return
        self.setFormat(0, len(text), fmt)


class LogView(QPlainTextEdit):
    """Read-only terminal output: monospace, follows new lines unless scrolled up."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setMaximumBlockCount(20000)
        self.setFrameShape(QPlainTextEdit.NoFrame)
        self.setVerticalScrollBar(fluentqt.ScrollBar(Qt.Vertical, self))
        self.setHorizontalScrollBar(fluentqt.ScrollBar(Qt.Horizontal, self))
        self.follow = True
        self._pending: list[str] = []
        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._flush)
        self._highlighter = _LogHighlighter(self.document())
        self._restyle()
        theme.bus().changed.connect(self._restyle)

    def _restyle(self) -> None:
        c = theme.colors()
        self.setFont(theme.mono_font(13))
        pal = self.palette()
        bg = c["bgCanvas"] if not theme.is_dark() else QColor(0, 0, 0, 90)
        pal.setColor(pal.ColorRole.Base, bg)
        pal.setColor(pal.ColorRole.Text, c["textPrimary"])
        self.setPalette(pal)
        self._highlighter.rehighlight()

    def set_follow(self, on: bool) -> None:
        self.follow = on
        if on:
            self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())

    def append_line(self, line: str) -> None:
        self._pending.append(line)
        if not self._timer.isActive():
            self._timer.start()

    def set_lines(self, lines: list[str]) -> None:
        self._pending.clear()
        self.setPlainText("\n".join(lines))
        if self.follow:
            self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())

    def _flush(self) -> None:
        if not self._pending:
            self._timer.stop()
            return
        bar = self.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 2
        self.appendPlainText("\n".join(self._pending))
        self._pending.clear()
        if self.follow and at_end:
            bar.setValue(bar.maximum())

    def text_lines(self) -> list[str]:
        return self.toPlainText().splitlines() + self._pending


class LayerStrip(QWidget):
    """One segment per Dockerfile step: cached, built, running, waiting, failed."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.total = 0
        self.current = 0
        self.cached: set[int] = set()
        self.failed = False
        self.finished = False
        self.setFixedHeight(12)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        theme.bus().changed.connect(self.update)

    def reset(self) -> None:
        self.total, self.current, self.cached, self.failed, self.finished = 0, 0, set(), False, False
        self.update()

    def set_step(self, current: int, total: int) -> None:
        self.total = max(self.total, total)
        self.current = max(self.current, current)
        self.update()

    def mark_cached(self, step: int) -> None:
        self.cached.add(step)
        self.update()

    def paintEvent(self, _event):
        c = theme.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.total:
            # Steps not known yet (build starting): one waiting segment, never a blank gap.
            rect = QRectF(0.5, 1.5, self.width() - 1, 9)
            if self.finished or self.failed:
                p.setPen(Qt.NoPen)
                p.setBrush(c["systemCritical"] if self.failed else c["accentDefault"])
                rect = QRectF(0, 1, self.width(), 10)
            else:
                p.setPen(QPen(c["strokeSecondary"], 1))
                p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect, 3, 3)
            return
        gap, n, h = 4, self.total, 10
        w = max(2.0, (self.width() - gap * (n - 1)) / n)
        for i in range(n):
            step = i + 1
            x = i * (w + gap)
            rect = QRectF(x, 1, w, h)
            if self.failed and step == self.current:
                p.setPen(Qt.NoPen); p.setBrush(c["systemCritical"])
            elif step in self.cached:
                p.setPen(Qt.NoPen); p.setBrush(c["strokeSecondary"])
            elif step < self.current or (self.finished and step <= self.current):
                p.setPen(Qt.NoPen); p.setBrush(c["accentDefault"])
            elif step == self.current:
                p.setPen(QPen(c["accentDefault"], 1.5)); p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(rect.adjusted(0.75, 0.75, -0.75, -0.75), 3, 3)
                p.setPen(Qt.NoPen); p.setBrush(c["accentDefault"])
                rect = QRectF(x, 1, w * 0.6, h)
            else:
                p.setPen(QPen(c["strokeSecondary"], 1)); p.setBrush(Qt.NoBrush)
                rect = rect.adjusted(0.5, 0.5, -0.5, -0.5)
            p.drawRoundedRect(rect, 3, 3)


class LegendSwatch(QWidget):
    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setFixedSize(16, 16)
        theme.bus().changed.connect(self.update)

    def paintEvent(self, _e):
        c = theme.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(0.5, 3.5, 15, 9)
        if self.kind == "cached":
            p.setPen(Qt.NoPen); p.setBrush(c["strokeSecondary"])
        elif self.kind == "built":
            p.setPen(Qt.NoPen); p.setBrush(c["accentDefault"])
        elif self.kind == "running":
            p.setPen(QPen(c["accentDefault"], 1.5)); p.setBrush(Qt.NoBrush)
        elif self.kind == "failed":
            p.setPen(Qt.NoPen); p.setBrush(c["systemCritical"])
        else:
            p.setPen(QPen(c["strokeSecondary"], 1)); p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 2, 2)


def legend_item(kind: str, text: str) -> QWidget:
    return widget_of(hbox(LegendSwatch(kind), label(text, FontRole.Caption, SECONDARY), spacing=6))


_MARK_LEGS = ([(455, 240), (545, 240), (326.2, 618.9), (215.4, 655)],
              [(570, 283.3), (784.6, 655), (673.8, 618.9), (525, 361.2)])
_MARK_ARROW = [(500, 430), (599.3, 602), (500, 530), (400.7, 602)]


_MARK_CENTER = (500.0, 447.5)  # center of the mark's bounding box
_MARK_WIDTH = 569.2
# Same framing as branding/autonomous-systems-icon.svg and -mark.svg: centered, nudged
# up slightly so the wide base does not look low.
ICON_FRAME = (0.62, 0.488)  # mark width, center height (fractions of the tile)
MARK_FRAME = (1.0, 0.4824)


def paint_mark(p: QPainter, size: float, frame: tuple[float, float], legs: QColor, arrow: QColor) -> None:
    width, center_y = frame
    k = size * width / _MARK_WIDTH
    p.save()
    p.translate(size / 2, size * center_y)
    p.scale(k, k)
    p.translate(-_MARK_CENTER[0], -_MARK_CENTER[1])
    p.setPen(Qt.NoPen)
    p.setBrush(legs)
    for pts in _MARK_LEGS:
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
    p.setBrush(arrow)
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in _MARK_ARROW]))
    p.restore()


def brand_icon(size: int = 128, tile: bool = False):
    """The TFC mark as an icon. tile=True draws the logo's near-black tile (for the window/taskbar icon)."""
    from PySide6.QtGui import QIcon, QPixmap

    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    dark = tile or theme.is_dark()
    if tile:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#070B14"))
        p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.18, size * 0.18)
    paint_mark(p, size, ICON_FRAME if tile else MARK_FRAME,
               QColor("#F4F1EA") if dark else QColor("#070B14"), QColor("#00E5FF") if dark else QColor("#00A8C6"))
    p.end()
    return QIcon(pix)


class BrandMark(QWidget):
    """The TFC mark painted from the logo geometry (text color + logo cyan)."""

    def __init__(self, size: int = 18, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        theme.bus().changed.connect(self.update)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        paint_mark(p, self.width(), MARK_FRAME, theme.color("textPrimary"),
                   QColor("#00E5FF") if theme.is_dark() else QColor("#00A8C6"))


# --------------------------------------------------------------------------
# Page scaffolding
# --------------------------------------------------------------------------

class Page(fluentqt.ScrollView):
    """Scrollable page: title, then content, max width 880, left aligned."""

    def __init__(self, title: str = "", parent=None):
        super().__init__(parent)
        self.setFrameShape(fluentqt.ScrollView.NoFrame)
        holder = QWidget()
        outer = QHBoxLayout(holder)
        outer.setContentsMargins(0, 0, 0, 0)
        self.body = QWidget()
        self.body.setMaximumWidth(PAGE_MAX_WIDTH)
        self.content = QVBoxLayout(self.body)
        self.content.setContentsMargins(40, 28, 40, 24)
        self.content.setSpacing(12)
        self.title = label(title, FontRole.Title)
        self.content.addWidget(self.title)
        self.title.setVisible(bool(title))
        outer.addWidget(self.body, 1)
        outer.addStretch(0)
        self.setWidgetResizable(True)
        self.setOwnedContentWidget(holder)

    def add(self, widget_or_layout) -> None:
        if isinstance(widget_or_layout, QLayout):
            self.content.addLayout(widget_or_layout)
        else:
            self.content.addWidget(widget_or_layout)

    def finish(self) -> None:
        self.content.addStretch(1)


def section_header(text: str, *trailing) -> QHBoxLayout:
    return hbox(label(text, FontRole.BodyStrong), "stretch", *trailing, spacing=8)


def clear_layout(layout: QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())
