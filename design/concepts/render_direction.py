"""Render the approved tfc-asdev direction (revision 2) as static FluentQt mockups.

Revision 2 feedback: less text, group items and use icons, default Fluent accent
instead of the logo cyan, one clear focus per screen.

Screens (fixture ``first-setup-build-desktop``):
  review-apply   Review & apply while the image builds (checklist frame)
  build-view     Image build view (layer strip + large output)
  docker-step    Docker wizard step with the mount map

Usage (from the tfc-asdev folder):
    .venv\\Scripts\\python design\\concepts\\render_direction.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import render_concepts as rc  # noqa: E402  (shared helpers and fixture)
import fluentqt  # noqa: E402
from fluentqt import FontRole  # noqa: E402
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QFontMetrics, QPainter, QPen  # noqa: E402
from PySide6.QtWidgets import QApplication, QGridLayout, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent.parent / "direction"

label, icon, button, icon_button, hbox = rc.label, rc.icon, rc.button, rc.icon_button, rc.hbox
SECONDARY, TERTIARY = rc.SECONDARY, rc.TERTIARY
SUBTLE = fluentqt.Button.ButtonStyle.Subtle
ACCENT = fluentqt.Button.ButtonStyle.Accent

GROUP_ICONS = {"Workspace": "folder", "Docker": "cube", "Shortcuts": "window_console"}

# Text size presets (saved as ui.text_scale); Ctrl + / Ctrl - / Ctrl 0 step through them.
TEXT_SCALES = [(0.9, "Small"), (1.0, "Default"), (1.15, "Large"), (1.3, "Larger")]


def sc(px: int) -> int:
    """Scale a row height with the text size so text never clips."""
    return round(px * max(1.0, fluentqt.font_scale()))

# Short task titles: the object is named once, details live in tooltips.
SHORT_TASKS = {
    "Create folders in ~/tfc-autonomous": "Folders",
    "Clone autonomous-systems-docker": "docker",
    "Clone autonomous-systems-vehicle": "vehicle",
    "Clone autonomous-systems-core": "core",
    "Clone autonomous-systems-io": "io",
    "Clone autonomous-systems-simulation": "simulation",
    "Build image tfc-ros2-jazzy:desktop": "Build image",
    "Create container tfc-autonomous": "Create container",
    "Install the tfc command": "tfc command",
    "Add aliases to ~/.bashrc": "Aliases",
}


def rail(current: int, error_index: int | None = None) -> QWidget:
    w = QWidget()
    w.setFixedWidth(232)
    lay = QVBoxLayout(w)
    lay.setContentsMargins(20, 24, 16, 20)
    lay.setSpacing(16)
    stepper = fluentqt.Stepper(orientation=Qt.Vertical)
    for title, _desc in rc.STEPS:
        stepper.addItem(fluentqt.StepperItem(title))
    for i in range(current):
        stepper.setItemState(i, fluentqt.Stepper.State.Completed)
    if error_index is not None:
        stepper.setItemState(error_index, fluentqt.Stepper.State.Error)
    stepper.setCurrentIndex(current)
    stepper.setAnimationEnabled(False)
    lay.addWidget(stepper)
    lay.addStretch(1)
    return w


def frame(rail_index: int, main: QWidget, primary: str, primary_enabled: bool, left_action: str,
          error_index: int | None = None) -> QWidget:
    root = QWidget()
    outer = QHBoxLayout(root)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    outer.addWidget(rail(rail_index, error_index))
    outer.addWidget(fluentqt.Divider(Qt.Vertical))
    col = QVBoxLayout()
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(0)
    col.addWidget(main, 1)
    col.addWidget(fluentqt.Divider(Qt.Horizontal))
    col.addWidget(rc.footer(primary, primary_enabled, [button(left_action)]))
    outer.addLayout(col, 1)
    return root


def page(title: str) -> tuple[QWidget, QVBoxLayout]:
    w = QWidget()
    outer = QHBoxLayout(w)
    outer.setContentsMargins(0, 0, 0, 0)
    body = QWidget()
    body.setMaximumWidth(880)
    lay = QVBoxLayout(body)
    lay.setContentsMargins(40, 28, 40, 16)
    lay.setSpacing(12)
    lay.addWidget(label(title, FontRole.Title))
    outer.addWidget(body, 1)
    outer.addStretch(0)
    return w, lay


def count_chip(status: str, count: int) -> QWidget:
    w = QWidget()
    w.setLayout(hbox(rc.status_widget(status, 16), label(str(count), FontRole.Caption, SECONDARY), spacing=2))
    w.setToolTip(f"{count} {status}")
    return w


def group_header(name: str, chips: list[QWidget], expanded: bool, trailing: QWidget | None = None) -> QWidget:
    w = QWidget()
    w.setFixedHeight(sc(44))
    items = [icon(GROUP_ICONS[name], 20), label(name, FontRole.BodyStrong), "stretch"]
    items += chips
    if trailing is not None:
        items.append(trailing)
    items.append(icon("chevron_up" if expanded else "chevron_down", 16, rc.colors()["textSecondary"]))
    w.setLayout(hbox(*items, spacing=12, margins=(16, 0, 16, 0)))
    return w


def task_row(status: str, title: str, tooltip: str, trailing: QWidget | None = None) -> QWidget:
    w = QWidget()
    w.setFixedHeight(sc(36))
    w.setToolTip(tooltip)
    items = [rc.status_widget(status, 16),
             label(title, FontRole.Body, TERTIARY if status == "waiting" else None), "stretch"]
    if trailing is not None:
        items.append(trailing)
    w.setLayout(hbox(*items, spacing=12, margins=(48, 0, 16, 0)))
    return w


# --------------------------------------------------------------------------
# Screen 1: Review & apply while building
# --------------------------------------------------------------------------

def review_apply() -> QWidget:
    main, lay = page("Review & apply")
    done, total = rc.task_counts()
    overall = rc.FillBar(minimum=0, maximum=total, value=done + 0.6)
    lay.addLayout(hbox(overall, label(f"{done} of {total}", FontRole.Body, SECONDARY), spacing=12))
    lay.addSpacing(8)

    # Workspace: finished, collapsed to one row.
    ws = fluentqt.Card()
    wl = QVBoxLayout(ws)
    wl.setContentsMargins(0, 0, 0, 0)
    wl.addWidget(group_header("Workspace", [count_chip("done", 5), count_chip("warning", 1)], False))
    lay.addWidget(ws)

    # Docker: active, expanded.
    dk = fluentqt.Card()
    dl = QVBoxLayout(dk)
    dl.setContentsMargins(0, 0, 0, 8)
    dl.setSpacing(0)
    dl.addWidget(group_header("Docker", [], True))
    dl.addWidget(fluentqt.Divider(Qt.Horizontal))
    dl.addWidget(task_row("running", "Build image", "tfc-ros2-jazzy:desktop",
                          label("12:47", FontRole.Caption, SECONDARY)))
    build = QWidget()
    bl = QVBoxLayout(build)
    bl.setContentsMargins(76, 0, 16, 8)
    bl.setSpacing(6)
    bl.addLayout(hbox(rc.FillBar(minimum=0, maximum=rc.BUILD_STEPS, value=rc.BUILD_CURRENT - 0.4),
                      label(f"{rc.BUILD_CURRENT} / {rc.BUILD_STEPS}", FontRole.Caption, SECONDARY),
                      button("Show output", SUBTLE, "window_console"), spacing=12))
    dl.addWidget(build)
    dl.addWidget(task_row("waiting", "Create container", "tfc-autonomous"))
    lay.addWidget(dk)

    # Shortcuts: waiting, collapsed.
    sc = fluentqt.Card()
    sl = QVBoxLayout(sc)
    sl.setContentsMargins(0, 0, 0, 0)
    sl.addWidget(group_header("Shortcuts", [count_chip("waiting", 2)], False))
    lay.addWidget(sc)

    lay.addStretch(1)
    return frame(3, main, "Finish", False, "Cancel")


# --------------------------------------------------------------------------
# Screen 2: Image build view
# --------------------------------------------------------------------------

class CompactLayerStrip(rc.LayerStrip):
    """Segments only; step numbers are in tooltips and the caption."""

    def __init__(self, failed: bool = False, parent=None):
        super().__init__(parent)
        self.failed = failed
        self.setFixedHeight(12)

    def paintEvent(self, _event):
        c = rc.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        gap, n, h = 4, rc.BUILD_STEPS, 10
        w = (self.width() - gap * (n - 1)) / n
        for i in range(n):
            step = i + 1
            x = i * (w + gap)
            rect = QRectF(x, 1, w, h)
            if self.failed and step == rc.BUILD_CURRENT:
                p.setPen(Qt.NoPen); p.setBrush(c["systemCritical"])
            elif step in rc.BUILD_CACHED:
                p.setPen(Qt.NoPen); p.setBrush(c["strokeSecondary"])
            elif step < rc.BUILD_CURRENT:
                p.setPen(Qt.NoPen); p.setBrush(c["accentDefault"])
            elif step == rc.BUILD_CURRENT:
                p.setPen(QPen(c["accentDefault"], 1.5)); p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(rect.adjusted(0.75, 0.75, -0.75, -0.75), 3, 3)
                p.setPen(Qt.NoPen); p.setBrush(c["accentDefault"])
                rect = QRectF(x, 1, w * 0.68, h)
            else:
                p.setPen(QPen(c["strokeSecondary"], 1)); p.setBrush(Qt.NoBrush)
                rect = rect.adjusted(0.5, 0.5, -0.5, -0.5)
            p.drawRoundedRect(rect, 3, 3)


def build_view() -> QWidget:
    main = QWidget()
    lay = QVBoxLayout(main)
    lay.setContentsMargins(32, 20, 32, 20)
    lay.setSpacing(12)
    back = icon_button("arrow_left", "Back to Review & apply")
    lay.addLayout(hbox(back, icon("cube", 24), label("Building image", FontRole.Subtitle), "stretch",
                       icon("timer", 16, rc.colors()["textSecondary"]), label("12:47", FontRole.Body, SECONDARY), 12,
                       button("Stop build", None, "stop"), spacing=8))
    lay.addLayout(hbox(label(f"Step {rc.BUILD_CURRENT} of {rc.BUILD_STEPS}", FontRole.BodyStrong),
                       label(rc.BUILD_TITLES[rc.BUILD_CURRENT - 1], FontRole.Body, SECONDARY), "stretch",
                       rc.legend_item("cached", "Cached"), 12, rc.legend_item("built", "Built"), 12,
                       rc.legend_item("running", "Running"), 12, rc.legend_item("waiting", "Waiting"),
                       spacing=8))
    lay.addWidget(CompactLayerStrip())
    lay.addSpacing(4)
    lay.addLayout(hbox("stretch",
                       fluentqt.ToggleSwitch(isOn=True, onContent="Follow", offContent="Follow"), 8,
                       icon_button("copy", "Copy output"), icon_button("save", "Save log"), spacing=4))
    lay.addWidget(rc.LogPanel(rc.LOG_LINES, 13), 1)
    return frame(3, main, "Finish", False, "Cancel")


# --------------------------------------------------------------------------
# Screen 3: Docker step with the mount map
# --------------------------------------------------------------------------

class Arrow(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(40, 32)

    def paintEvent(self, _e):
        c = rc.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(c["strokeStrong"], 1.2))
        y = self.height() / 2
        p.drawLine(QPointF(4, y), QPointF(self.width() - 6, y))
        p.drawLine(QPointF(self.width() - 11, y - 4), QPointF(self.width() - 6, y))
        p.drawLine(QPointF(self.width() - 11, y + 4), QPointF(self.width() - 6, y))


def setting_row(glyph_name: str, title: str, control: QWidget) -> fluentqt.Card:
    card = fluentqt.Card()
    card.setFixedHeight(sc(56))
    card.setLayout(hbox(icon(glyph_name, 20), label(title, FontRole.Body), "stretch", control,
                        spacing=14, margins=(16, 0, 16, 0)))
    return card


def mount_row(host: str, cont: str, expanded: bool | None = None) -> QWidget:
    w = QWidget()
    w.setFixedHeight(sc(40))
    items = []
    if expanded is not None:
        items.append(icon("chevron_down" if expanded else "chevron_right", 16, rc.colors()["textSecondary"]))
    else:
        items.append(24)
    items.append(icon("folder", 20))
    host_lbl = label(host, FontRole.Body, elide=Qt.ElideMiddle)
    items += [host_lbl, Arrow()]
    cont_lbl = label(cont, FontRole.Body, elide=Qt.ElideMiddle)
    cont_lbl.setFont(rc.mono_font(13))
    items += [cont_lbl, icon_button("more_horizontal", "Edit mount")]
    lay = hbox(*items, spacing=10, margins=(12, 0, 8, 0))
    lay.setStretchFactor(host_lbl, 4)
    lay.setStretchFactor(cont_lbl, 5)
    w.setLayout(lay)
    return w


def docker_step() -> QWidget:
    main, lay = page("Docker")

    platform = fluentqt.ComboBox()
    platform.addItems(["Desktop (x86_64)", "Jetson (aarch64)"])
    platform.setMinimumWidth(200)
    name = fluentqt.LineEdit()
    name.setText("tfc-autonomous")
    name.setMinimumWidth(200)
    enter = fluentqt.ComboBox()
    enter.addItems(["vehicle", "simulation", "core", "io", "docker"])
    enter.setMinimumWidth(200)

    lay.addWidget(setting_row("desktop", "Platform", platform))
    lay.addWidget(setting_row("cube", "Container name", name))
    lay.addWidget(setting_row("arrow_enter", "tfc enter opens", enter))
    lay.addSpacing(12)

    lay.addLayout(hbox(label("Folders in the container", FontRole.BodyStrong), "stretch",
                       button("Add folder", SUBTLE, "add"), spacing=8))
    mounts = fluentqt.Card()
    ml = QVBoxLayout(mounts)
    ml.setContentsMargins(0, 4, 0, 4)
    ml.setSpacing(0)
    ml.addWidget(mount_row("repositories", "/workspace", expanded=False))
    for host, cont, _mode in rc.MOUNTS[1:]:
        ml.addWidget(fluentqt.Divider(Qt.Horizontal))
        ml.addWidget(mount_row(host.split("/", 2)[-1], cont))
    lay.addWidget(mounts)
    lay.addStretch(1)
    return frame(1, main, "Next", True, "Cancel")


# --------------------------------------------------------------------------
# Error feedback screens
# --------------------------------------------------------------------------

ERROR_LOG_TAIL = [
    "#13 612.9 ERROR: Could not install packages due to an OSError: [Errno 28] No space left on device",
    "#13 ERROR: process \"/bin/sh -c python3 -m pip install --pre torch torchvision\" did not complete successfully: exit code: 1",
    "ERROR: failed to solve: process \"/bin/sh -c python3 -m pip install --pre torch torchvision\" did not complete successfully: exit code: 1",
]


def info_bar(severity, title: str, message: str, action: QWidget | None = None) -> fluentqt.InfoBar:
    """Page-level message: full width, one line when it fits (switches to multi-line when narrow)."""
    bar = fluentqt.InfoBar(title=title, message=message, severity=severity, isClosable=False, isOpen=True)
    bar.setSingleLine(True)
    bar.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    bar.setPreferredWidth(10000)
    if action is not None:
        bar.setActionWidget(action)
    return bar


def inline_error(text: str, indent: int) -> QHBoxLayout:
    """Field/row-level message under the affected row: critical icon + caption."""
    return hbox(indent, rc.status_widget("failed", 16), label(text, FontRole.Caption, SECONDARY), "stretch",
                spacing=6)


ERROR = fluentqt.InfoBar.InfoBarSeverity.Error


def failed_task_row(title: str, reason: str, actions: list[QWidget]) -> QWidget:
    """Failed task: critical icon, title, one-line reason, actions on the right."""
    w = QWidget()
    w.setFixedHeight(sc(52))
    col = QVBoxLayout()
    col.setSpacing(0)
    col.addWidget(label(title, FontRole.Body))
    col.addWidget(label(reason, FontRole.Caption, SECONDARY, elide=Qt.ElideRight))
    lay = QHBoxLayout(w)
    lay.setContentsMargins(48, 0, 16, 0)
    lay.setSpacing(12)
    lay.addWidget(rc.status_widget("failed", 16))
    lay.addLayout(col, 1)
    for a in actions:
        lay.addWidget(a)
    return w


def review_apply_failed() -> QWidget:
    main, lay = page("Review & apply")
    done, total = rc.task_counts()
    overall = rc.FillBar(minimum=0, maximum=total, value=done)
    overall.setShowError(True)
    lay.addLayout(hbox(overall, label(f"{done} of {total}", FontRole.Body, SECONDARY), spacing=12))
    lay.addWidget(info_bar(ERROR, "Setup stopped",
                           "Finished tasks are kept. Fix the problem, then retry."))

    ws = fluentqt.Card()
    QVBoxLayout(ws).addWidget(group_header("Workspace", [count_chip("done", 5), count_chip("warning", 1)], False))
    ws.layout().setContentsMargins(0, 0, 0, 0)
    lay.addWidget(ws)

    dk = fluentqt.Card()
    dl = QVBoxLayout(dk)
    dl.setContentsMargins(0, 0, 0, 8)
    dl.setSpacing(0)
    dl.addWidget(group_header("Docker", [count_chip("failed", 1)], True))
    dl.addWidget(fluentqt.Divider(Qt.Horizontal))
    dl.addWidget(failed_task_row("Build image", "No space left on device (step 9 of 14)",
                                 [button("Show output", SUBTLE, "window_console")]))
    dl.addWidget(task_row("blocked", "Create container", "Waits for the image",
                          label("Blocked", FontRole.Caption, TERTIARY)))
    lay.addWidget(dk)

    sc_card = fluentqt.Card()
    QVBoxLayout(sc_card).addWidget(group_header("Shortcuts", [count_chip("blocked", 2)], False))
    sc_card.layout().setContentsMargins(0, 0, 0, 0)
    lay.addWidget(sc_card)
    lay.addStretch(1)
    return frame(3, main, "Retry", True, "Cancel", error_index=3)


def build_view_failed() -> QWidget:
    c = rc.colors()
    main = QWidget()
    lay = QVBoxLayout(main)
    lay.setContentsMargins(32, 20, 32, 20)
    lay.setSpacing(12)
    lay.addLayout(hbox(icon_button("arrow_left", "Back to Review & apply"), icon("cube", 24),
                       label("Build failed", FontRole.Subtitle), "stretch",
                       icon("timer", 16, c["textSecondary"]), label("14:02", FontRole.Body, SECONDARY), spacing=8))
    step = label(f"Failed at step {rc.BUILD_CURRENT} of {rc.BUILD_STEPS}", FontRole.BodyStrong)
    step.setTextColorRole(fluentqt.Label.TextColorRole.Critical)
    lay.addLayout(hbox(step, label(rc.BUILD_TITLES[rc.BUILD_CURRENT - 1], FontRole.Body, SECONDARY), "stretch",
                       rc.legend_item("cached", "Cached"), 12, rc.legend_item("built", "Built"), 12,
                       legend_failed(), 12, rc.legend_item("waiting", "Waiting"), spacing=8))
    lay.addWidget(CompactLayerStrip(failed=True))
    lay.addWidget(info_bar(ERROR, "No space left on device",
                           "The image needs about 25 GB free. Free up disk space, then retry.",
                           button("Copy error", None, "copy")))
    lay.addLayout(hbox("stretch", fluentqt.ToggleSwitch(isOn=True, onContent="Follow", offContent="Follow"), 8,
                       icon_button("copy", "Copy output"), icon_button("save", "Save log"), spacing=4))
    lay.addWidget(rc.LogPanel(rc.LOG_LINES + ERROR_LOG_TAIL, 13), 1)
    return frame(3, main, "Retry", True, "Cancel", error_index=3)


def legend_failed() -> QWidget:
    c = rc.colors()

    class Swatch(QWidget):
        def paintEvent(self, _e):
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(c["systemCritical"])
            p.drawRoundedRect(QRectF(0.5, 3.5, 15, 9), 2, 2)

    sw = Swatch()
    sw.setFixedSize(16, 16)
    w = QWidget()
    w.setLayout(hbox(sw, label("Failed", FontRole.Caption, SECONDARY), spacing=6))
    return w


def docker_step_invalid() -> QWidget:
    c = rc.colors()
    main, lay = page("Docker")
    platform = fluentqt.ComboBox()
    platform.addItems(["Desktop (x86_64)", "Jetson (aarch64)"])
    platform.setMinimumWidth(200)
    lay.addWidget(setting_row("desktop", "Platform", platform))

    # Container name with inline validation.
    name = fluentqt.LineEdit()
    name.setText("TFC autonomous")
    name.setMinimumWidth(200)
    field = fluentqt.Field()
    field.setEditor(name)
    field.setValidationState(fluentqt.Field.ValidationState.Error)
    name_card = fluentqt.Card()
    ncl = QVBoxLayout(name_card)
    ncl.setContentsMargins(16, 10, 16, 10)
    ncl.setSpacing(4)
    ncl.addLayout(hbox(icon("cube", 20), label("Container name", FontRole.Body), "stretch", field, spacing=14))
    ncl.addLayout(inline_error("Use lowercase letters, numbers, - or _", 34))
    lay.addWidget(name_card)

    enter = fluentqt.ComboBox()
    enter.addItems(["vehicle", "simulation", "core", "io", "docker"])
    enter.setMinimumWidth(200)
    lay.addWidget(setting_row("arrow_enter", "tfc enter opens", enter))
    lay.addSpacing(12)

    lay.addLayout(hbox(label("Folders in the container", FontRole.BodyStrong), count_chip("failed", 1), "stretch",
                       button("Add folder", SUBTLE, "add"), spacing=8))
    mounts = fluentqt.Card()
    ml = QVBoxLayout(mounts)
    ml.setContentsMargins(0, 4, 0, 4)
    ml.setSpacing(0)
    ml.addWidget(mount_row("repositories", "/workspace", expanded=False))
    rows = [("data/logs", "/data/logs", False), ("data/rosbags", "/data/rosbags", False),
            ("data/models", "/data/logs", True)]
    for host, cont, bad in rows:
        ml.addWidget(fluentqt.Divider(Qt.Horizontal))
        row = mount_row(host, cont)
        if bad:
            row.setToolTip("/data/logs is already used by data/logs")
            wrap = QWidget()
            wl = QVBoxLayout(wrap)
            wl.setContentsMargins(0, 0, 0, 8)
            wl.setSpacing(0)
            wl.addWidget(row)
            wl.addLayout(inline_error("/data/logs is already used by data/logs", 64))
            ml.addWidget(wrap)
        else:
            ml.addWidget(row)
    lay.addWidget(mounts)
    lay.addStretch(1)
    return frame(1, main, "Next", False, "Cancel", error_index=1)


def check_row(status: str, title: str, detail: QWidget | None = None) -> QWidget:
    w = QWidget()
    col = QVBoxLayout(w)
    col.setContentsMargins(16, 8, 16, 8)
    col.setSpacing(6)
    col.addLayout(hbox(rc.status_widget(status, 20), label(title, FontRole.Body), "stretch", spacing=12))
    if detail is not None:
        holder = QHBoxLayout()
        holder.setContentsMargins(36, 0, 0, 0)
        holder.addWidget(detail)
        col.addLayout(holder)
    return w


def command_box(cmd: str) -> QWidget:
    c = rc.colors()
    box = fluentqt.Card()
    lbl = label(cmd, FontRole.Body)
    lbl.setFont(rc.mono_font(13))
    box.setLayout(hbox(lbl, "stretch", icon_button("copy", "Copy command"), spacing=8, margins=(12, 2, 4, 2)))
    return box


def start_check_failed() -> QWidget:
    root = QWidget()
    outer = QHBoxLayout(root)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.addStretch(1)
    body = QWidget()
    body.setFixedWidth(640)
    lay = QVBoxLayout(body)
    lay.setContentsMargins(0, 40, 0, 24)
    lay.setSpacing(12)
    lay.addLayout(hbox(rc.BrandMark(40), 8, label("Set up your environment", FontRole.Title), "stretch", spacing=8))
    lay.addSpacing(12)

    card = fluentqt.Card()
    cl = QVBoxLayout(card)
    cl.setContentsMargins(0, 4, 0, 4)
    cl.setSpacing(0)
    header = hbox(label("System check", FontRole.BodyStrong), "stretch", count_chip("done", 4),
                  count_chip("failed", 2), 8, button("Check again", SUBTLE, "arrow_clockwise"),
                  spacing=10, margins=(16, 6, 12, 6))
    cl.addLayout(header)
    cl.addWidget(fluentqt.Divider(Qt.Horizontal))

    docker_fix = QWidget()
    dfl = QVBoxLayout(docker_fix)
    dfl.setContentsMargins(0, 0, 0, 0)
    dfl.setSpacing(6)
    dfl.addWidget(label("Your user is not in the docker group. Run this, then log out and back in:",
                        FontRole.Caption, SECONDARY, wrap=True))
    dfl.addWidget(command_box("sudo usermod -aG docker $USER"))
    cl.addWidget(check_row("failed", "Docker permission", docker_fix))
    cl.addWidget(fluentqt.Divider(Qt.Horizontal))

    ssh_fix = QWidget()
    sfl = QHBoxLayout(ssh_fix)
    sfl.setContentsMargins(0, 0, 0, 0)
    sfl.setSpacing(8)
    sfl.addWidget(label("No access to autonomous-systems-io.", FontRole.Caption, SECONDARY))
    sfl.addWidget(fluentqt.HyperlinkButton("How to add an SSH key",
                                           "https://docs.github.com/en/authentication/connecting-to-github-with-ssh"))
    sfl.addStretch(1)
    cl.addWidget(check_row("failed", "SSH access to repositories", ssh_fix))
    cl.addWidget(fluentqt.Divider(Qt.Horizontal))
    for t in ("Docker", "NVIDIA Container Toolkit", "git", "Platform: Desktop (x86_64)"):
        cl.addWidget(check_row("done", t))
    lay.addWidget(card)
    lay.addSpacing(8)

    start = fluentqt.CompoundButton("Start with recommended settings", "Folders, repositories and shortcuts")
    start.setIconGlyph(rc.glyph("play", 20), 20)
    start.setEnabled(False)
    imp = fluentqt.CompoundButton("Import configuration file", "Use a .tfc.json exported from another machine")
    imp.setIconGlyph(rc.glyph("arrow_import", 20), 20)
    imp.setEnabled(False)
    lay.addLayout(hbox(start, imp, spacing=12))
    lay.addWidget(label("Fix the 2 failed checks to continue.", FontRole.Caption, TERTIARY))
    lay.addStretch(1)
    outer.addWidget(body)
    outer.addStretch(1)
    return root


def text_size_flyout(current: float) -> fluentqt.Card:
    """Content of the Flyout anchored to the title-bar text size button."""
    card = fluentqt.Card()
    card.setFixedWidth(300)
    lay = QVBoxLayout(card)
    lay.setContentsMargins(16, 12, 16, 12)
    lay.setSpacing(10)
    index = next(i for i, (s, _n) in enumerate(TEXT_SCALES) if s == current)
    name = TEXT_SCALES[index][1]
    lay.addLayout(hbox(label("Text size", FontRole.BodyStrong), "stretch",
                       label(f"{name} · {round(current * 100)}%", FontRole.Caption, SECONDARY), spacing=8))
    slider = fluentqt.Slider(Qt.Horizontal)
    slider.setRange(0, len(TEXT_SCALES) - 1)
    slider.setValue(index)
    slider.setPageStep(1)
    small_a = label("A", FontRole.Caption)
    big_a = label("A", FontRole.Subtitle)
    lay.addLayout(hbox(small_a, slider, big_a, spacing=10))
    lay.addLayout(hbox(label("Ctrl + / Ctrl −", FontRole.Caption, TERTIARY), "stretch",
                       button("Reset", SUBTLE, "arrow_reset"), spacing=8))
    return card


SCREENS = [
    ("review-apply", review_apply),
    ("build-view", build_view),
    ("docker-step", docker_step),
]

# (file suffix, theme, text scale, screens, show flyout)
VARIANTS = [
    ("light", fluentqt.Theme.Light, 1.0, SCREENS, False),
    ("dark", fluentqt.Theme.Dark, 1.0, SCREENS, False),
    ("larger-light", fluentqt.Theme.Light, 1.3, [SCREENS[0], SCREENS[2]], False),
    ("larger-dark", fluentqt.Theme.Dark, 1.3, [SCREENS[1]], False),
    ("text-size-light", fluentqt.Theme.Light, 1.15, [SCREENS[0]], True),
]

ERROR_SCREENS = [
    ("error-start-check", start_check_failed),
    ("error-review-apply", review_apply_failed),
    ("error-build-view", build_view_failed),
    ("error-docker-step", docker_step_invalid),
]
VARIANTS += [
    ("light", fluentqt.Theme.Light, 1.0, ERROR_SCREENS, False),
    ("dark", fluentqt.Theme.Dark, 1.0, ERROR_SCREENS, False),
]

if len(sys.argv) > 1 and sys.argv[1] == "--errors":
    VARIANTS = VARIANTS[-2:]


def show_flyout(window, scale: float) -> None:
    content = window.contentWidget()
    fly = text_size_flyout(scale)
    fly.setParent(content)
    fly.adjustSize()
    btn = window._text_size_button
    anchor = btn.mapTo(window, btn.rect().bottomRight())
    top_left = content.mapFrom(window, anchor)
    fly.move(top_left.x() - fly.width() + 8, 6)
    fly.raise_()
    fly.show()


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    fluentqt.initialize_resources()
    app.setFont(fluentqt.font_for_role(FontRole.Body))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for suffix, theme, scale, screens, flyout in VARIANTS:
        fluentqt.reset_theme_tokens()
        fluentqt.set_theme(theme)
        fluentqt.set_font_scale(scale)
        app.setFont(fluentqt.font_for_role(FontRole.Body))
        rc.refresh_colors()
        for screen_id, factory in screens:
            window = rc.make_window(factory(), "Setup")
            window.show()
            rc.wait(300)
            if flyout:
                show_flyout(window, scale)
                rc.wait(200)
            out = OUT_DIR / f"{screen_id}-{suffix}.png"
            window.grab().save(str(out), "PNG")
            print(out)
            window.close()
            window.deleteLater()
            rc.wait(50)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
