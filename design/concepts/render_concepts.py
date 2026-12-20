"""Render the three tfc-asdev visual concepts as static FluentQt mockups.

Every concept shows the same moment (fixture ``first-setup-build-desktop``):
first-run setup, Review & apply step, image build in progress.

Usage (from the tfc-asdev folder):
    .venv\\Scripts\\python design\\concepts\\render_concepts.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "0")

import fluentqt
from fluentqt import FontRole
from PySide6.QtCore import QEventLoop, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

OUT_DIR = Path(__file__).resolve().parent
VIEWPORT = (1440, 900)
BRAND_SEED = "#00E5FF"

# --------------------------------------------------------------------------
# Shared content fixture
# --------------------------------------------------------------------------

STEPS = [
    ("Workspace", "~/tfc-autonomous · 5 repositories"),
    ("Docker", "Image and container"),
    ("Shortcuts", "tfc command · alias tfce"),
    ("Review & apply", "10 changes"),
]

# (group, status, title, detail, duration)
TASKS = [
    ("Workspace", "done", "Create folders in ~/tfc-autonomous", "repositories, data/logs, data/rosbags, data/models", "0:01"),
    ("Workspace", "done", "Clone autonomous-systems-docker", "Branch desktop", "0:04"),
    ("Workspace", "done", "Clone autonomous-systems-vehicle", "Branch main · with submodules", "0:21"),
    ("Workspace", "done", "Clone autonomous-systems-core", "Branch main · with submodules", "0:09"),
    ("Workspace", "done", "Clone autonomous-systems-io", "Branch main", "0:03"),
    ("Workspace", "warning", "Clone autonomous-systems-simulation",
     "Cloned with a warning: duplicate submodule entry for ros2_ws/src/core", "0:18"),
    ("Docker", "running", "Build image tfc-ros2-jazzy:desktop", "Step 9 of 14 · Installing PyTorch with pip", "12:47"),
    ("Docker", "waiting", "Create container tfc-autonomous", "Mounts repositories at /workspace", ""),
    ("Shortcuts", "waiting", "Install the tfc command", "~/.local/bin/tfc", ""),
    ("Shortcuts", "waiting", "Add aliases to ~/.bashrc", "tfce = tfc enter", ""),
]

BUILD_STEPS = 14
BUILD_CURRENT = 9  # 1-based, running
BUILD_CACHED = {1, 2, 3, 4, 5}  # steps reused from cache
BUILD_TITLES = [
    "FROM ubuntu:24.04",
    "ENV and build arguments",
    "apt-get install base packages",
    "Add ROS 2 and NVIDIA apt repositories",
    "Install NVIDIA libraries",
    "pip install numpy 1.26, casadi, onnx, pandas",
    "pip install bezier",
    "Install TensorRT Python bindings",
    "pip install --pre torch torchvision",
    "pip install ultralytics",
    "Install Video Depth Anything",
    "apt-get install ROS 2 Jazzy packages",
    "rosdep init and update",
    "Copy ROS helpers into the image",
]

LOG_LINES = [
    "#0 building with \"default\" instance using docker driver",
    "#1 [internal] load build definition from Dockerfile",
    "#1 transferring dockerfile: 7.48kB done",
    "#2 [internal] load metadata for docker.io/library/ubuntu:24.04",
    "#2 DONE 1.2s",
    "#3 [internal] load .dockerignore",
    "#4 [1/14] FROM docker.io/library/ubuntu:24.04@sha256:66460d557b25769b102175144d538d88219c077c678a49af4afca6fbfc1b5252",
    "#4 CACHED",
    "#5 [2/14] WORKDIR /workspace",
    "#5 CACHED",
    "#7 [3/14] RUN apt-get update && apt-get install -y --no-install-recommends bash-completion ...",
    "#7 CACHED",
    "#8 [4/14] RUN curl -sSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key ...",
    "#8 CACHED",
    "#9 [5/14] RUN apt-get update && apt-get install -y --no-install-recommends nvpl libcudss0-cuda-13 ...",
    "#9 CACHED",
    "#10 [6/14] RUN python3 -m pip install --ignore-installed \"numpy==1.26.4\" casadi onnx onnxslim pandas ...",
    "#10 41.37 Successfully installed casadi-3.7.2 onnx-1.19.1 onnxslim-0.1.71 pandas-2.3.3 polars-1.35.2",
    "#10 DONE 44.1s",
    "#11 [7/14] RUN python3 -m pip install --no-deps bezier==2024.6.20",
    "#11 DONE 3.2s",
    "#12 [8/14] RUN apt-get install -y python3-libnvinfer=10.16.1.11-1+cuda13.2",
    "#12 DONE 58.9s",
    "#13 [9/14] RUN python3 -m pip install --pre torch torchvision --extra-index-url https://download.pytorch.org/whl/cu130",
    "#13 4.112 Looking in indexes: https://pypi.org/simple, https://download.pytorch.org/whl/cu130",
    "#13 9.870 Collecting torch",
    "#13 10.02   Downloading torch-2.10.0+cu130-cp312-cp312-manylinux_2_28_x86_64.whl (899.7 MB)",
    "#13 412.5      612.3/899.7 MB 18.4 MB/s eta 0:00:16",
]

MOUNTS = [
    ("~/tfc-autonomous/repositories", "/workspace", "rw"),
    ("~/tfc-autonomous/data/logs", "/data/logs", "rw"),
    ("~/tfc-autonomous/data/rosbags", "/data/rosbags", "rw"),
    ("~/tfc-autonomous/data/models", "/data/models", "rw"),
]

REPOS = [
    ("vehicle", "autonomous-systems-vehicle", "done", "/workspace/autonomous-systems-vehicle", True),
    ("core", "autonomous-systems-core", "done", "/workspace/autonomous-systems-core", False),
    ("io", "autonomous-systems-io", "done", "/workspace/autonomous-systems-io", False),
    ("simulation", "autonomous-systems-simulation", "warning", "/workspace/autonomous-systems-simulation/ros2_ws", False),
    ("docker", "autonomous-systems-docker", "done", "/workspace/autonomous-systems-docker", False),
]

SYSTEM_SUMMARY = "Desktop · x86_64 · NVIDIA GeForce RTX 3060 · Ubuntu 24.04"

# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

_COLORS: dict = {}


def colors() -> dict:
    return _COLORS


def is_dark() -> bool:
    return fluentqt.current_theme() == fluentqt.Theme.Dark


def refresh_colors() -> None:
    probe = QWidget()
    _COLORS.clear()
    _COLORS.update(fluentqt.widget_theme_tokens(probe)["colors"])
    probe.deleteLater()


def glyph(name: str, size: int = 20) -> str:
    return f"ic_fluent_{name}_{size}_regular"


def label(text: str, role=FontRole.Body, color_role=None, wrap=False, elide=None) -> fluentqt.Label:
    w = fluentqt.Label(text)
    w.setFluentTypography(role)
    if color_role is not None:
        w.setTextColorRole(color_role)
    if wrap:
        w.setWordWrap(True)
    if elide is not None:
        w.setTextElideMode(elide)
        w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        w.setToolTip(text)
    return w


SECONDARY = fluentqt.Label.TextColorRole.Secondary
TERTIARY = fluentqt.Label.TextColorRole.Tertiary
ACCENT_TEXT = fluentqt.Label.TextColorRole.Accent


def icon(name: str, size: int = 20, color: QColor | None = None) -> fluentqt.FontIcon:
    w = fluentqt.FontIcon(glyph(name, 20), iconSize=size)
    if color is not None:
        w.setColor(color)
    w.setFixedSize(size + 4, size + 4)
    return w


def stretch_x(w: QWidget) -> QWidget:
    w.setSizePolicy(QSizePolicy.Expanding, w.sizePolicy().verticalPolicy())
    return w


class FillBar(fluentqt.ProgressBar):
    """ProgressBar whose bar fills the available width (default bar width is fixed)."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(120)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setBarWidth(self.width())


def status_widget(status: str, size: int = 20) -> QWidget:
    c = colors()
    if status == "running":
        ring = fluentqt.ProgressRing(isActive=True, isIndeterminate=True)
        ring.setRingSize(fluentqt.ProgressRing.ProgressRingSize.Small)
        ring.setFixedSize(size + 4, size + 4)
        return ring
    mapping = {
        "done": ("checkmark_circle", c["systemSuccess"]),
        "warning": ("warning", c["systemCaution"]),
        "failed": ("dismiss_circle", c["systemCritical"]),
        "waiting": ("circle", c["textTertiary"]),
        "skipped": ("subtract_circle", c["textTertiary"]),
        "blocked": ("subtract_circle", c["textTertiary"]),
        "info": ("info", c["systemInfo"]),
    }
    name, col = mapping[status]
    return icon(name, size, col)


def button(text: str, style=None, glyph_name: str | None = None, enabled: bool = True) -> fluentqt.Button:
    b = fluentqt.Button(text)
    if style is not None:
        b.setFluentStyle(style)
    if glyph_name:
        b.setIconGlyph(glyph(glyph_name, 20), 16)
        b.setFluentLayout(fluentqt.Button.ButtonLayout.IconBefore if text else fluentqt.Button.ButtonLayout.IconOnly)
    b.setEnabled(enabled)
    return b


def icon_button(glyph_name: str, tooltip: str) -> fluentqt.Button:
    b = fluentqt.Button("")
    b.setFluentStyle(fluentqt.Button.ButtonStyle.Subtle)
    b.setIconGlyph(glyph(glyph_name, 20), 16)
    b.setFluentLayout(fluentqt.Button.ButtonLayout.IconOnly)
    b.setToolTip(tooltip)
    b.setAccessibleName(tooltip)
    b.setFixedSize(32, 32)
    return b


MONO_FAMILIES = ["Cascadia Mono", "Consolas", "Ubuntu Mono", "DejaVu Sans Mono", "Noto Sans Mono"]


def mono_font(point_px: int = 12) -> QFont:
    available = set(QFontDatabase.families())
    family = next((f for f in MONO_FAMILIES if f in available), None)
    f = QFont(family) if family else QFontDatabase.systemFont(QFontDatabase.FixedFont)
    f.setStyleHint(QFont.Monospace)
    f.setPixelSize(round(point_px * fluentqt.font_scale()))
    return f


def hbox(*widgets, spacing=8, margins=(0, 0, 0, 0)) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for w in widgets:
        if w == "stretch":
            lay.addStretch(1)
        elif isinstance(w, int):
            lay.addSpacing(w)
        else:
            lay.addWidget(w)
    return lay


class BrandMark(QWidget):
    """The TFC 'A' mark (60 degree legs and arrow) painted from the logo geometry."""

    def __init__(self, size: int = 20, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, _event):
        c = colors()
        dark = is_dark()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s = self.width() / 600.0
        p.scale(s, s)
        p.translate(-215, -240)
        p.setPen(Qt.NoPen)
        p.setBrush(c["textPrimary"])
        for pts in ([(455, 240), (545, 240), (326.2, 618.9), (215.4, 655)],
                    [(570, 283.3), (784.6, 655), (673.8, 618.9), (525, 361.2)]):
            p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
        p.setBrush(QColor("#00E5FF") if dark else QColor("#00A8C6"))
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in [(500, 430), (599.3, 602), (500, 530), (400.7, 602)]]))


class LogPanel(QWidget):
    """Read-only terminal output surface (monospace, ANSI stripped, auto-follow)."""

    def __init__(self, lines: list[str], font_px: int = 12, parent=None):
        super().__init__(parent)
        self.lines = lines
        self.font = mono_font(font_px)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumHeight(QFontMetrics(self.font).lineSpacing() * 4 + 16)

    def paintEvent(self, _event):
        c = colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(c["strokeCard"], 1))
        p.setBrush(c["bgCanvas"] if not is_dark() else QColor(0, 0, 0, 70))
        p.drawRoundedRect(r, 4, 4)
        p.setFont(self.font)
        fm = QFontMetrics(self.font)
        lh = fm.lineSpacing()
        max_lines = max(1, (self.height() - 16) // lh)
        lines = self.lines[-max_lines:]
        y = self.height() - 10 - lh * len(lines) + fm.ascent()
        width = self.width() - 24
        for line in lines:
            col = c["textPrimary"]
            if line.endswith("CACHED") or " DONE " in line:
                col = c["textSecondary"]
            if line.startswith(f"#13 [{BUILD_CURRENT}/"):
                col = c["textAccentPrimary"]
            if "ERROR" in line:
                col = c["systemCritical"]
            p.setPen(col)
            p.drawText(12, int(y), fm.elidedText(line, Qt.ElideRight, width))
            y += lh


class LayerStrip(QWidget):
    """One segment per Dockerfile step: cached, built, running, waiting."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(28)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, _event):
        c = colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        gap = 4
        n = BUILD_STEPS
        w = (self.width() - gap * (n - 1)) / n
        h = 12
        font = fluentqt.font_for_role(FontRole.Caption)
        p.setFont(font)
        for i in range(n):
            step = i + 1
            x = i * (w + gap)
            rect = QRectF(x, 0, w, h)
            if step in BUILD_CACHED:
                p.setPen(Qt.NoPen)
                p.setBrush(c["strokeSecondary"])
            elif step < BUILD_CURRENT:
                p.setPen(Qt.NoPen)
                p.setBrush(c["accentDefault"])
            elif step == BUILD_CURRENT:
                p.setPen(QPen(c["accentDefault"], 1.5))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(rect.adjusted(0.75, 0.75, -0.75, -0.75), 3, 3)
                p.setPen(Qt.NoPen)
                p.setBrush(c["accentDefault"])
                rect = QRectF(x, 0, w * 0.68, h)
            else:
                p.setPen(QPen(c["strokeSecondary"], 1))
                p.setBrush(Qt.NoBrush)
                rect = rect.adjusted(0.5, 0.5, -0.5, -0.5)
            p.drawRoundedRect(rect, 3, 3)
            p.setPen(c["textPrimary"] if step == BUILD_CURRENT else c["textTertiary"])
            p.drawText(QRectF(x, h + 2, w, 14), Qt.AlignHCenter | Qt.AlignTop, str(step))


def legend_item(kind: str, text: str) -> QWidget:
    c = colors()

    class Swatch(QWidget):
        def paintEvent(self, _e):
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            r = QRectF(0.5, 3.5, 15, 9)
            if kind == "cached":
                p.setPen(Qt.NoPen); p.setBrush(c["strokeSecondary"])
            elif kind == "built":
                p.setPen(Qt.NoPen); p.setBrush(c["accentDefault"])
            elif kind == "running":
                p.setPen(QPen(c["accentDefault"], 1.5)); p.setBrush(Qt.NoBrush)
            else:
                p.setPen(QPen(c["strokeSecondary"], 1)); p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, 2, 2)

    sw = Swatch()
    sw.setFixedSize(16, 16)
    w = QWidget()
    w.setLayout(hbox(sw, label(text, FontRole.Caption, SECONDARY), spacing=6))
    return w


def make_window(content: QWidget, subtitle: str) -> fluentqt.Window:
    window = fluentqt.Window()
    window.setWindowTitle("TFC Autonomous Systems")
    window.setCustomWindowChromeEnabled(True)
    window.setBackdropEffect(fluentqt.BackdropEffect.Solid)
    tb = window.titleBar()
    tb.setTitleBarHeight(44)
    title_content = QWidget()
    dark = is_dark()
    theme_btn = icon_button("weather_sunny" if dark else "weather_moon",
                            "Switch to light theme" if dark else "Switch to dark theme")
    text_btn = icon_button("text_font_size", "Text size")
    window._text_size_button = text_btn
    title_content.setLayout(hbox(
        BrandMark(18), 4,
        label("TFC Autonomous Systems", FontRole.BodyStrong),
        label(subtitle, FontRole.Caption, SECONDARY),
        "stretch",
        text_btn,
        theme_btn,
        spacing=4, margins=(14, 0, 8, 0)))
    tb.setContentWidget(title_content)
    window.setContentWidget(content)
    window.resize(*VIEWPORT)
    window._keep = [title_content, content]
    return window


def footer(primary_text: str, primary_enabled: bool, extra_left: list | None = None) -> QWidget:
    w = QWidget()
    items = list(extra_left or [])
    items += ["stretch",
              button("Back", enabled=False),
              button(primary_text, fluentqt.Button.ButtonStyle.Accent, enabled=primary_enabled)]
    w.setLayout(hbox(*items, spacing=8, margins=(24, 12, 24, 16)))
    return w


def task_counts() -> tuple[int, int]:
    done = sum(1 for t in TASKS if t[1] in ("done", "warning"))
    return done, len(TASKS)


# --------------------------------------------------------------------------
# Concept A: Pre-flight checklist
# --------------------------------------------------------------------------

def concept_checklist() -> QWidget:
    root = QWidget()
    outer = QHBoxLayout(root)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)

    # Left rail: vertical stepper that becomes the navigation pane after setup.
    rail = QWidget()
    rail.setFixedWidth(300)
    rail_lay = QVBoxLayout(rail)
    rail_lay.setContentsMargins(20, 20, 16, 20)
    rail_lay.setSpacing(12)
    rail_lay.addWidget(label("Set up your environment", FontRole.Subtitle))
    stepper = fluentqt.Stepper(orientation=Qt.Vertical)
    for title, desc in STEPS:
        stepper.addItem(fluentqt.StepperItem(title, desc))
    for i in range(3):
        stepper.setItemState(i, fluentqt.Stepper.State.Completed)
    stepper.setCurrentIndex(3)
    stepper.setAnimationEnabled(False)
    rail_lay.addWidget(stepper)
    rail_lay.addStretch(1)
    sys_card = fluentqt.Card()
    sys_lay = QVBoxLayout(sys_card)
    sys_lay.setContentsMargins(12, 10, 12, 10)
    sys_lay.setSpacing(2)
    sys_lay.addLayout(hbox(icon("desktop", 16), label("This computer", FontRole.BodyStrong), "stretch", spacing=6))
    sys_lay.addWidget(label(SYSTEM_SUMMARY, FontRole.Caption, SECONDARY, wrap=True))
    rail_lay.addWidget(sys_card)
    outer.addWidget(rail)
    outer.addWidget(fluentqt.Divider(Qt.Vertical))

    # Main column.
    main = QWidget()
    main_lay = QVBoxLayout(main)
    main_lay.setContentsMargins(0, 0, 0, 0)
    main_lay.setSpacing(0)

    body = QWidget()
    body.setMaximumWidth(1000)
    b = QVBoxLayout(body)
    b.setContentsMargins(40, 24, 40, 8)
    b.setSpacing(4)
    b.addWidget(label("Review & apply", FontRole.Title))
    done, total = task_counts()
    b.addWidget(label(f"Applying {total} changes to this computer · {done} of {total} done", FontRole.Body, SECONDARY))
    b.addSpacing(10)
    overall = FillBar(minimum=0, maximum=total, value=done + 0.6)
    b.addWidget(overall)
    b.addSpacing(12)

    current_group = None
    for group, status, title, detail, duration in TASKS:
        if group != current_group:
            current_group = group
            if group != "Workspace":
                b.addSpacing(10)
            b.addWidget(label(group, FontRole.BodyStrong))
            b.addSpacing(2)
        row = QWidget()
        row.setFixedHeight(34 if status not in ("warning", "running") else 46)
        rl = QHBoxLayout(row)
        rl.setContentsMargins(4, 0, 4, 0)
        rl.setSpacing(12)
        rl.addWidget(status_widget(status), 0, Qt.AlignTop if status == "warning" else Qt.AlignVCenter)
        text_col = QVBoxLayout()
        text_col.setSpacing(0)
        t = label(title, FontRole.Body if status == "waiting" else FontRole.Body,
                  TERTIARY if status == "waiting" else None)
        text_col.addWidget(t)
        if status in ("warning", "running"):
            d = label(detail, FontRole.Caption, SECONDARY, elide=Qt.ElideRight)
            text_col.addWidget(d)
        rl.addLayout(text_col, 1)
        if status not in ("warning", "running"):
            rl.addWidget(label(detail, FontRole.Caption, TERTIARY, elide=Qt.ElideMiddle), 1)
        dur = label(duration, FontRole.Caption, SECONDARY)
        dur.setMinimumWidth(44)
        dur.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        rl.addWidget(dur)
        b.addWidget(row)

        if status == "running":
            detail_card = fluentqt.Card()
            dl = QVBoxLayout(detail_card)
            dl.setContentsMargins(16, 12, 16, 12)
            dl.setSpacing(8)
            prog_row = QHBoxLayout()
            prog_row.setSpacing(12)
            pb = FillBar(minimum=0, maximum=BUILD_STEPS, value=BUILD_CURRENT - 0.4)
            prog_row.addWidget(pb, 1)
            prog_row.addWidget(label(f"Step {BUILD_CURRENT} of {BUILD_STEPS}", FontRole.Caption, SECONDARY))
            prog_row.addSpacing(8)
            prog_row.addWidget(icon_button("copy", "Copy output"))
            prog_row.addWidget(icon_button("save", "Save log"))
            prog_row.addWidget(button("Full output", fluentqt.Button.ButtonStyle.Subtle, "open"))
            dl.addLayout(prog_row)
            log = LogPanel(LOG_LINES, 12)
            log.setFixedHeight(QFontMetrics(mono_font(12)).lineSpacing() * 4 + 20)
            dl.addWidget(log)
            wrap = QWidget()
            wl = QHBoxLayout(wrap)
            wl.setContentsMargins(40, 0, 4, 6)
            wl.addWidget(detail_card)
            b.addWidget(wrap)

    b.addStretch(1)
    center = QHBoxLayout()
    center.addWidget(body, 1)
    center.addStretch(0)
    main_lay.addLayout(center, 1)
    main_lay.addWidget(fluentqt.Divider(Qt.Horizontal))
    main_lay.addWidget(footer("Finish", False, [button("Cancel apply", fluentqt.Button.ButtonStyle.Standard)]))
    outer.addWidget(main, 1)
    return root


# --------------------------------------------------------------------------
# Concept B: Build console
# --------------------------------------------------------------------------

def concept_console() -> QWidget:
    root = QWidget()
    lay = QVBoxLayout(root)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)

    top = QWidget()
    tl = QVBoxLayout(top)
    tl.setContentsMargins(24, 12, 24, 12)
    stepper = fluentqt.Stepper(orientation=Qt.Horizontal)
    for title, _desc in STEPS:
        stepper.addItem(fluentqt.StepperItem(title))
    for i in range(3):
        stepper.setItemState(i, fluentqt.Stepper.State.Completed)
    stepper.setCurrentIndex(3)
    stepper.setAnimationEnabled(False)
    tl.addWidget(stepper)
    lay.addWidget(top)
    lay.addWidget(fluentqt.Divider(Qt.Horizontal))

    split = QHBoxLayout()
    split.setContentsMargins(0, 0, 0, 0)
    split.setSpacing(0)

    # Plan column.
    plan = QWidget()
    plan.setFixedWidth(400)
    pl = QVBoxLayout(plan)
    pl.setContentsMargins(20, 16, 16, 16)
    pl.setSpacing(2)
    done, total = task_counts()
    pl.addLayout(hbox(label("Apply plan", FontRole.BodyStrong), "stretch",
                      label(f"{done} of {total}", FontRole.Caption, SECONDARY)))
    pl.addSpacing(8)
    for _group, status, title, detail, duration in TASKS:
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(8, 4, 8, 4)
        rl.setSpacing(10)
        rl.addWidget(status_widget(status, 16), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(label(title, FontRole.BodyStrong if status == "running" else FontRole.Body,
                            TERTIARY if status == "waiting" else None, elide=Qt.ElideRight))
        if status == "warning":
            col.addWidget(label("Cloned with a warning", FontRole.Caption, SECONDARY))
        elif status == "running":
            col.addWidget(label(f"Step {BUILD_CURRENT} of {BUILD_STEPS}", FontRole.Caption, SECONDARY))
        rl.addLayout(col, 1)
        rl.addWidget(label(duration, FontRole.Caption, SECONDARY), 0, Qt.AlignTop)
        if status == "running":
            row.setAutoFillBackground(False)
            card = fluentqt.Card()
            cl = QVBoxLayout(card)
            cl.setContentsMargins(0, 0, 0, 0)
            cl.addWidget(row)
            pl.addWidget(card)
        else:
            pl.addWidget(row)
    pl.addStretch(1)
    info = fluentqt.InfoBar(title="Simulation cloned with a warning",
                            message="Duplicate submodule entry for ros2_ws/src/core. The clone works; fix .gitmodules upstream.",
                            severity=fluentqt.InfoBar.InfoBarSeverity.Warning, isClosable=False, isOpen=True)
    info.setSingleLine(False)
    pl.addWidget(info)
    split.addWidget(plan)
    split.addWidget(fluentqt.Divider(Qt.Vertical))

    # Console column (hero).
    console = QWidget()
    cl = QVBoxLayout(console)
    cl.setContentsMargins(24, 16, 24, 16)
    cl.setSpacing(10)
    head = hbox(icon("cube", 24), label("Building tfc-ros2-jazzy:desktop", FontRole.Subtitle), "stretch",
                icon("timer", 16, colors()["textSecondary"]), label("12:47", FontRole.Body, SECONDARY), 8,
                button("Cancel build", None, "dismiss"), spacing=8)
    cl.addLayout(head)
    cl.addWidget(label(f"Step {BUILD_CURRENT} of {BUILD_STEPS} · {BUILD_TITLES[BUILD_CURRENT - 1]}",
                       FontRole.Body, SECONDARY))
    cl.addSpacing(4)
    cl.addWidget(LayerStrip())
    cl.addLayout(hbox(legend_item("cached", "Reused from cache"), 12, legend_item("built", "Built"), 12,
                      legend_item("running", "Running"), 12, legend_item("waiting", "Waiting"), "stretch",
                      spacing=0))
    cl.addSpacing(6)
    toolbar = hbox(label("Output", FontRole.BodyStrong), "stretch",
                   fluentqt.ToggleSwitch(isOn=True, onContent="Follow output", offContent="Follow output"), 8,
                   icon_button("copy", "Copy output"), icon_button("save", "Save log"),
                   spacing=4)
    cl.addLayout(toolbar)
    log_lines = LOG_LINES * 1
    cl.addWidget(LogPanel(log_lines, 13), 1)
    split.addWidget(console, 1)

    lay.addLayout(split, 1)
    lay.addWidget(fluentqt.Divider(Qt.Horizontal))
    lay.addWidget(footer("Finish", False, [button("Cancel apply")]))
    return root


# --------------------------------------------------------------------------
# Concept C: Mount map
# --------------------------------------------------------------------------

class ConnectorLayer(QWidget):
    """Draws host-to-container connectors between registered row anchors."""

    def __init__(self, parent):
        super().__init__(parent)
        self.links: list[tuple[QWidget, QWidget, str]] = []
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, _e):
        c = colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for src, dst, state in self.links:
            a = src.mapTo(self.parentWidget(), src.rect().topRight()) + src.rect().center() * 0
            a = QPointF(src.mapTo(self.parentWidget(), src.rect().topLeft()).x() + src.width(),
                        src.mapTo(self.parentWidget(), src.rect().topLeft()).y() + src.height() / 2)
            b = QPointF(dst.mapTo(self.parentWidget(), dst.rect().topLeft()).x(),
                        dst.mapTo(self.parentWidget(), dst.rect().topLeft()).y() + dst.height() / 2)
            col = c["accentDefault"] if state == "active" else c["strokeSecondary"]
            pen = QPen(col, 1.5 if state == "active" else 1)
            if state == "pending":
                pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            mid = (a.x() + b.x()) / 2
            path_pts = [a, QPointF(mid, a.y()), QPointF(mid, b.y()), b]
            for i in range(3):
                p.drawLine(path_pts[i], path_pts[i + 1])
            p.setBrush(col)
            p.setPen(Qt.NoPen)
            p.drawEllipse(a, 3, 3)
            arrow = QPolygonF([QPointF(b.x(), b.y()), QPointF(b.x() - 7, b.y() - 4), QPointF(b.x() - 7, b.y() + 4)])
            p.drawPolygon(arrow)


def node_card(title: str, caption: str | None, status: str | None, emphasis: bool = False,
              trailing: QWidget | None = None, mono_title: bool = False) -> fluentqt.Card:
    """Single-line node: status, title, right-aligned caption."""
    card = fluentqt.Card()
    card.setFixedHeight(32)
    l = QHBoxLayout(card)
    l.setContentsMargins(12, 0, 12, 0)
    l.setSpacing(10)
    if status:
        l.addWidget(status_widget(status, 16))
    t = label(title, FontRole.BodyStrong if emphasis else FontRole.Body, elide=Qt.ElideMiddle)
    if mono_title:
        t.setFont(mono_font(13))
    l.addWidget(t, 3)
    if caption:
        cap = label(caption, FontRole.Caption, SECONDARY, elide=Qt.ElideMiddle)
        cap.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        l.addWidget(cap, 2)
    if trailing is not None:
        l.addWidget(trailing)
    return card


def concept_map() -> QWidget:
    root = QWidget()
    lay = QVBoxLayout(root)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)

    top = QWidget()
    tl = QHBoxLayout(top)
    tl.setContentsMargins(24, 10, 24, 10)
    stepper = fluentqt.Stepper(orientation=Qt.Horizontal)
    for title, _desc in STEPS:
        stepper.addItem(fluentqt.StepperItem(title))
    for i in range(3):
        stepper.setItemState(i, fluentqt.Stepper.State.Completed)
    stepper.setCurrentIndex(3)
    stepper.setAnimationEnabled(False)
    stepper.setMinimumWidth(760)
    tl.addWidget(stepper)
    tl.addStretch(1)
    done, total = task_counts()
    tl.addWidget(label(f"{done} of {total} changes applied", FontRole.Caption, SECONDARY))
    lay.addWidget(top)
    lay.addWidget(fluentqt.Divider(Qt.Horizontal))

    canvas = QWidget()
    cv = QVBoxLayout(canvas)
    cv.setContentsMargins(32, 16, 32, 8)
    cv.setSpacing(8)
    cv.addWidget(label("Applying your setup", FontRole.Title))
    cv.addWidget(label("Each folder on this computer appears at a fixed path inside the container.",
                       FontRole.Body, SECONDARY))
    cv.addSpacing(8)

    grid_host = QWidget()
    grid = QGridLayout(grid_host)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(96)
    grid.setVerticalSpacing(6)
    grid.setColumnStretch(0, 5)
    grid.setColumnStretch(1, 6)

    grid.addLayout(hbox(icon("desktop", 20), label("On this computer", FontRole.BodyStrong), "stretch"), 0, 0)
    grid.addLayout(hbox(icon("cube", 20), label("Inside the container", FontRole.BodyStrong), "stretch"), 0, 1)

    connectors = ConnectorLayer(grid_host)

    # Row 1: this computer <-> the container (with the image build inside it).
    comp = fluentqt.Card()
    comp.setMinimumHeight(88)
    compl = QVBoxLayout(comp)
    compl.setContentsMargins(14, 10, 14, 12)
    compl.setSpacing(4)
    compl.addWidget(label("~/tfc-autonomous", FontRole.BodyStrong))
    compl.addWidget(label(SYSTEM_SUMMARY, FontRole.Caption, SECONDARY, elide=Qt.ElideRight))
    compl.addStretch(1)

    cont = fluentqt.Card()
    cont.setMinimumHeight(88)
    cl = QVBoxLayout(cont)
    cl.setContentsMargins(14, 10, 14, 12)
    cl.setSpacing(6)
    cl.addLayout(hbox(label("tfc-autonomous", FontRole.BodyStrong),
                      label("created when the image is ready", FontRole.Caption, TERTIARY),
                      "stretch", label("12:47", FontRole.Caption, SECONDARY), spacing=8))
    cl.addLayout(hbox(status_widget("running", 16),
                      label(f"Building image tfc-ros2-jazzy:desktop · step {BUILD_CURRENT} of {BUILD_STEPS}",
                            FontRole.Body, elide=Qt.ElideRight), spacing=8))
    cl.addWidget(FillBar(minimum=0, maximum=BUILD_STEPS, value=BUILD_CURRENT - 0.4))
    grid.addWidget(comp, 1, 0)
    grid.addWidget(cont, 1, 1)
    connectors.links.append((comp, cont, "active"))

    row = 2
    host_repos = node_card("repositories", "~/tfc-autonomous/repositories", "done", emphasis=True)
    cont_ws = node_card("/workspace", "read-write", None, emphasis=True, mono_title=True)
    grid.addWidget(host_repos, row, 0)
    grid.addWidget(cont_ws, row, 1)
    connectors.links.append((host_repos, cont_ws, "pending"))
    row += 1
    for repo_id, folder, status, cpath, is_default in REPOS:
        branch = "desktop" if repo_id == "docker" else "main"
        caption = f"cloned · {branch}" if status == "done" else "cloned with a warning"
        h = node_card(folder, caption, status)
        trailing = label("default", FontRole.Caption, ACCENT_TEXT) if is_default else None
        c_card = node_card(f"tfc enter {repo_id}", cpath.replace("/workspace/", "…/"), None,
                           trailing=trailing, mono_title=True)
        for card, col in ((h, 0), (c_card, 1)):
            wrap = QWidget()
            wl = QHBoxLayout(wrap)
            wl.setContentsMargins(28, 0, 0, 0)
            wl.addWidget(card)
            grid.addWidget(wrap, row, col)
        connectors.links.append((h, c_card, "pending"))
        row += 1
    for host, cont_path, _mode in MOUNTS[1:]:
        name = host.split("/", 2)[-1]
        h = node_card(name, "created", "done", emphasis=True)
        cc = node_card(cont_path, "read-write", None, emphasis=True, mono_title=True)
        grid.addWidget(h, row, 0)
        grid.addWidget(cc, row, 1)
        connectors.links.append((h, cc, "pending"))
        row += 1

    legend = hbox(label("Dashed lines become mounts when the container is created. "
                        "tfc enter <name> opens the container in that folder.", FontRole.Caption, TERTIARY),
                  "stretch")

    grid_host._connectors = connectors
    cv.addWidget(grid_host)
    cv.addLayout(legend)
    cv.addStretch(1)

    def place_connectors():
        connectors.setGeometry(grid_host.rect())
        connectors.raise_()
        connectors.update()

    grid_host.resizeEvent = lambda e: (QWidget.resizeEvent(grid_host, e), place_connectors())
    QTimer.singleShot(0, place_connectors)

    lay.addWidget(canvas, 1)

    # Collapsed output drawer.
    drawer = QWidget()
    dl = QVBoxLayout(drawer)
    dl.setContentsMargins(24, 8, 24, 8)
    dl.setSpacing(6)
    dl.addLayout(hbox(icon("window_console", 16), label("Build output", FontRole.BodyStrong),
                      label("last 3 lines", FontRole.Caption, TERTIARY), "stretch",
                      button("Copy", fluentqt.Button.ButtonStyle.Subtle, "copy"),
                      button("Expand output", fluentqt.Button.ButtonStyle.Subtle, "chevron_up"), spacing=8))
    lp = LogPanel(LOG_LINES, 12)
    lp.setFixedHeight(QFontMetrics(mono_font(12)).lineSpacing() * 3 + 18)
    dl.addWidget(lp)
    lay.addWidget(fluentqt.Divider(Qt.Horizontal))
    lay.addWidget(drawer)
    lay.addWidget(fluentqt.Divider(Qt.Horizontal))
    lay.addWidget(footer("Finish", False, [button("Cancel apply")]))
    return root


# --------------------------------------------------------------------------

CONCEPTS = [
    ("preflight-checklist", concept_checklist, "Setup"),
    ("build-console", concept_console, "Setup"),
    ("mount-map", concept_map, "Setup"),
]


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    fluentqt.initialize_resources()
    app.setFont(fluentqt.font_for_role(FontRole.Body))
    only = set(sys.argv[1:])
    for theme_name, theme in (("light", fluentqt.Theme.Light), ("dark", fluentqt.Theme.Dark)):
        fluentqt.set_theme(theme)
        fluentqt.apply_brand_seed(BRAND_SEED)
        refresh_colors()
        for concept_id, factory, subtitle in CONCEPTS:
            if only and concept_id not in only:
                continue
            window = make_window(factory(), subtitle)
            window.show()
            wait(400)
            out = OUT_DIR / f"{concept_id}-{theme_name}.png"
            window.grab().save(str(out), "PNG")
            print(out)
            window.close()
            window.deleteLater()
            wait(50)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
