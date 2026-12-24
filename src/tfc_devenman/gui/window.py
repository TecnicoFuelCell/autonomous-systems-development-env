"""Main window: title bar (mark, text size, theme) and routing between start, wizard and management."""

from __future__ import annotations

import json
import time

import fluentqt
from fluentqt import FontRole
from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import QStackedWidget, QVBoxLayout, QWidget

from tfc_devenman import APP_NAME, config as cfg
from tfc_devenman.gui import theme, widgets as w
from tfc_devenman.gui.model import SetupModel
from tfc_devenman.gui.pages.manage import ManagePage
from tfc_devenman.gui.pages.start import StartPage
from tfc_devenman.gui.pages.wizard import REVIEW, WizardPage


def _arrow_cursor(widget: QWidget) -> None:
    """Arrow cursor unless the widget chose one (the frame's resize zones do)."""
    if not widget.testAttribute(Qt.WA_SetCursor):
        widget.setCursor(Qt.ArrowCursor)


class ArrowCursorGuard(QObject):
    """Gives widgets added to the window later (dialogs, palettes) an arrow cursor."""

    def __init__(self, window: QWidget):
        super().__init__(window)
        self._window = window
        self._pending = False

    def eventFilter(self, obj, event):
        # The child is still being constructed here, so sweep once it is done (and has
        # set its own cursor, if any).
        if event.type() == QEvent.ChildAdded and not self._pending:
            self._pending = True
            QTimer.singleShot(0, self.sweep)
        return False

    def sweep(self) -> None:
        self._pending = False
        for child in self._window.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
            _arrow_cursor(child)


class TextSizeFlyout(fluentqt.Flyout):
    def __init__(self, window: "MainWindow", parent):
        super().__init__(parent)
        self.win = window
        self.setAnchorOffset(6)
        self.setClampToWindow(True)
        self.setFixedWidth(300)
        self.value = w.label("", FontRole.Caption, w.SECONDARY)
        self.slider = fluentqt.Slider(Qt.Horizontal)
        self.slider.setRange(0, len(theme.TEXT_SCALES) - 1)
        self.slider.setPageStep(1)
        self.slider.valueChanged.connect(lambda i: window.set_text_scale(theme.TEXT_SCALES[i][0]))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(10)
        lay.addLayout(w.hbox(w.label("Text size", FontRole.BodyStrong), "stretch", self.value))
        lay.addLayout(w.hbox(w.label("A", FontRole.Caption), self.slider, w.label("A", FontRole.Subtitle), spacing=10))
        lay.addLayout(w.hbox(w.label("Ctrl + / Ctrl −", FontRole.Caption, w.TERTIARY), "stretch",
                             w.button("Reset", "reset", w.SUBTLE, on_click=lambda: window.set_text_scale(1.0))))
        self.adjustSize()

    def sync(self, scale: float) -> None:
        idx = next((i for i, (s, _) in enumerate(theme.TEXT_SCALES) if abs(s - scale) < 1e-6), 1)
        self.slider.blockSignals(True)
        self.slider.setValue(idx)
        self.slider.blockSignals(False)
        self.value.setText(f"{theme.scale_label(scale)} · {round(scale * 100)}%")


class RunIndicator(fluentqt.Button):
    """Title-bar status of the apply in progress (or its unseen result); click to open it."""

    def __init__(self, parent=None):
        super().__init__("", parent)
        self.setFluentStyle(w.SUBTLE)
        self.setFixedHeight(32)
        self.status = w.StatusIcon("running", 16)
        self.text = w.label("", FontRole.Caption, fluentqt.Label.TextColorRole.Primary)
        self.task = w.label("", FontRole.Caption, w.SECONDARY, elide=Qt.ElideRight)
        self.setLayout(w.hbox(self.status, self.text, self.task, "stretch", spacing=6, margins=(8, 0, 10, 0)))
        for child in (self.status, self.text, self.task):
            child.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setVisible(False)

    def show_run(self, run) -> None:
        if run is None or (not run.active and run.seen):
            self.setVisible(False)
            return
        if run.state == "running":
            status, text, task, tip = ("running", f"Applying {min(run.done + 1, run.total)} of {run.total}",
                                       run.task or "", "Show progress")
        elif run.state == "stopping":
            status, text, task, tip = "running", "Stopping…", "", "Show progress"
        elif run.state == "done":
            status, text, task, tip = "done", "Changes applied", "", "Show the result"
        else:
            status, text, task, tip = "failed", "Apply failed", run.task or "", "Show what went wrong"
        self.status.set_status(status)
        self.text.setText(text)
        self.task.setText(task)
        self.task.setVisible(bool(task))
        self.setToolTip(tip)
        self.setAccessibleName(f"{text} {task}".strip())
        self.setVisible(True)
        for label, limit in ((self.text, 400), (self.task, 220)):
            label.ensurePolished()
            label.setFixedWidth(min(limit, label.fontMetrics().horizontalAdvance(label.text()) + 8))
        width = 8 + self.status.width() + 6 + self.text.width() + 10
        if task:
            width += 6 + self.task.width()
        self.setFixedWidth(width)


class MainWindow(fluentqt.Window):
    """Pass a model to open directly, or call show_splash() and attach(model) when startup work is done."""

    SPLASH_MIN_SECONDS = 0.8

    def __init__(self, model: SetupModel | None = None, demo: bool = False):
        super().__init__()
        self.model: SetupModel | None = None
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(w.brand_icon(256, tile=True))
        self.setCustomWindowChromeEnabled(True)
        self.resize(1280, 820)
        self.setMinimumSize(900, 600)

        tb = self.titleBar()
        tb.setTitleBarHeight(44)
        self.demo = demo
        self.context = w.label("", FontRole.Caption, w.SECONDARY)
        self.text_btn = w.icon_button("text_size", "Text size", self._show_text_size)
        self.theme_btn = w.icon_button("theme_dark", "Switch to dark theme", self._toggle_theme)
        self.mark = w.BrandMark(18)
        self.run_indicator = RunIndicator()
        self.run_indicator.clicked.connect(self.show_run)
        title = QWidget()
        title.setLayout(w.hbox(self.mark, 6, w.label(APP_NAME, FontRole.BodyStrong),
                               self.context, "stretch", self.run_indicator, 8, self.text_btn, self.theme_btn,
                               spacing=4, margins=(14, 0, 8, 0)))
        tb.setContentWidget(title)
        self._title = title

        self.stack = QStackedWidget()
        self.setContentWidget(self.stack)
        # FluentQt's Linux frame sets a resize cursor on the whole window from its edge
        # zones and can miss the leave event; explicit cursors keep it out of the content,
        # including dialogs, palettes and flyouts that are added to the window later.
        for widget in (tb, title, self.stack, *self.findChildren(QWidget, options=Qt.FindDirectChildrenOnly)):
            _arrow_cursor(widget)
        self._cursor_guard = ArrowCursorGuard(self)
        self.installEventFilter(self._cursor_guard)
        self.flyout = TextSizeFlyout(self, self.stack)
        self.start_page: StartPage | None = None
        self.wizard: WizardPage | None = None
        self.manage: ManagePage | None = None

        for keys, delta in ((("Ctrl+=", "Ctrl++"), 1), (("Ctrl+-",), -1)):
            for key in keys:
                QShortcut(QKeySequence(key), self, activated=lambda d=delta: self.step_text_scale(d))
        QShortcut(QKeySequence("Ctrl+0"), self, activated=lambda: self.set_text_scale(1.0))
        theme.bus().changed.connect(self._sync_theme_button)
        self._sync_theme_button()
        self.splash: fluentqt.SplashScreen | None = None
        self._close_when_idle = False
        self._splash_started = 0.0
        self._pending_ui: dict = {}
        self._startup_ui: dict = {}
        if model is not None:
            self.attach(model)

    # ---------------------------------------------------------------- startup
    def show_splash(self) -> None:
        splash = fluentqt.SplashScreen(self.stack)
        splash.setIcon(w.brand_icon(128))
        splash.setTitle(APP_NAME)
        splash.setSubtitle("Development environment")
        splash.setText("Loading settings")
        splash.setProgress(0, 3)
        splash.setTransitionTarget(self.mark)
        splash.show()
        splash.raise_()
        self.splash = splash
        self._splash_started = time.monotonic()

    def splash_step(self, done: int, text: str) -> None:
        if self.splash is not None:
            self.splash.setProgress(done, 3)
            self.splash.setText(text)

    def attach(self, model: SetupModel) -> None:
        self.model = model
        model.run_changed.connect(self._run_changed)
        # Coming back to the app (e.g. after deleting something in a terminal) re-checks the computer.
        QGuiApplication.instance().applicationStateChanged.connect(
            lambda state: state == Qt.ApplicationActive and self.manage is not None
            and self.stack.currentWidget() is self.manage and model.refresh_drift())
        for key, value in self._pending_ui.items():
            model.set_ui(key, value)
        self._pending_ui.clear()
        self.route()
        if self.splash is not None:
            self.splash_step(3, "Opening")
            remaining = self.SPLASH_MIN_SECONDS - (time.monotonic() - self._splash_started)
            splash = self.splash
            QTimer.singleShot(max(0, int(remaining * 1000)), splash.dismiss)
            splash.dismissed.connect(lambda: setattr(self, "splash", None))

    # ---------------------------------------------------------------- routing
    def route(self) -> None:
        m = self.model
        if m.has_config:
            self.show_manage()
        elif m.has_draft:
            self.show_wizard(m.wizard_step())
        else:
            self.show_start()

    def _set_page(self, page: QWidget, context: str) -> None:
        if self.stack.indexOf(page) < 0:
            self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)
        parts = [p for p in (context, "demo" if self.demo else "") if p]
        self.context.setText(" · ".join(parts))

    def show_start(self) -> None:
        if self.start_page is None:
            self.start_page = StartPage(self.model)
            self.start_page.start_requested.connect(lambda: self.show_wizard(0))
            self.start_page.import_requested.connect(self._import_file)
        self._set_page(self.start_page, "Setup")

    def show_wizard(self, step: int = 0, imported: bool = False, notice=None) -> None:
        if self.model.applying:
            self.show_run()
            return
        if self.wizard is None:
            self.wizard = WizardPage(self.model)
            self.wizard.finished.connect(self.show_manage)
            self.wizard.cancelled.connect(self._wizard_cancelled)
        self._set_page(self.wizard, "Setup")
        self.wizard.start_at(step, imported, notice)

    def _wizard_cancelled(self) -> None:
        if self.model.has_config:
            self.model.discard()
            self.show_manage()
        else:
            self.show_start()

    def show_manage(self) -> None:
        if self.manage is None:
            self.manage = ManagePage(self.model)
            self.manage.rerun_setup.connect(lambda: self.show_wizard(0))
        self._set_page(self.manage, "")
        self.manage.nav.select("dashboard")

    def show_run(self) -> None:
        """Open the Review & apply view that owns the current (or last) apply."""
        run = self.model.run if self.model else None
        if run is None:
            return
        if self.wizard is not None and run.view is self.wizard.review:
            self._set_page(self.wizard, "Setup")
            if self.wizard.step != REVIEW:
                self.wizard.go(REVIEW)
        elif self.manage is not None and run.view is self.manage.review:
            self._set_page(self.manage, "")
            self.manage.show_review()
        self.model.mark_run_seen()

    def _run_changed(self) -> None:
        self.run_indicator.show_run(self.model.run)
        if self._close_when_idle and not self.model.applying:
            QTimer.singleShot(0, self.close)

    def _import_file(self, path: str) -> None:
        try:
            data = json.loads(open(path, encoding="utf-8").read())
        except (OSError, ValueError) as exc:
            self._import_error(str(exc))
            return
        overrides, issues = cfg.import_config(data)
        if issues:
            self._import_error(issues[0].message)
            return
        if self.model.overrides.get("ui"):
            overrides["ui"] = self.model.overrides["ui"]
        self.model.replace(overrides)
        self.show_wizard(REVIEW, imported=True,
                         notice=(w.SEV_INFO, "Settings imported", "Check the steps, or apply them as they are."))

    def _import_error(self, message: str) -> None:
        if self.start_page is not None:
            w.clear_layout(self.start_page.banner)
            self.start_page.banner.addWidget(w.info_bar(w.SEV_ERROR, "Could not import the settings", message))

    # ---------------------------------------------------------------- preferences
    def _ui_get(self, key: str, default):
        if self.model is None:
            return self._pending_ui.get(key, self._startup_ui.get(key, default))
        return self.model.get(f"ui.{key}", default)

    def _ui_set(self, key: str, value) -> None:
        if self.model is None:
            self._pending_ui[key] = value
        else:
            self.model.set_ui(key, value)

    def set_startup_ui(self, ui: dict) -> None:
        """Preferences read before the model exists (so the splash already uses them)."""
        self._startup_ui = dict(ui)

    def _toggle_theme(self) -> None:
        new = "light" if theme.is_dark() else "dark"
        self._ui_set("theme", new)
        theme.apply(new, self._ui_get("text_scale", 1.0))
        if self.manage is not None:
            self.manage.settings.sync()

    def _sync_theme_button(self) -> None:
        dark = theme.is_dark()
        self.theme_btn.setIconGlyph(w.glyph("theme_light" if dark else "theme_dark"), 16)
        tip = "Switch to light theme" if dark else "Switch to dark theme"
        self.theme_btn.setToolTip(tip)
        self.theme_btn.setAccessibleName(tip)

    def set_text_scale(self, scale: float) -> None:
        self._ui_set("text_scale", scale)
        theme.apply(self._ui_get("theme", "system"), scale)
        self.flyout.sync(scale)
        if self.manage is not None:
            self.manage.settings.sync()

    def step_text_scale(self, delta: int) -> None:
        scales = [s for s, _ in theme.TEXT_SCALES]
        current = self._ui_get("text_scale", 1.0)
        idx = min(range(len(scales)), key=lambda i: abs(scales[i] - current))
        self.set_text_scale(scales[max(0, min(len(scales) - 1, idx + delta))])

    def _show_text_size(self) -> None:
        self.flyout.sync(self._ui_get("text_scale", 1.0))
        if self.flyout.isOpen():
            self.flyout.close()
        else:
            self.flyout.showAt(self.text_btn)

    def closeEvent(self, event):
        if self.model is None:
            super().closeEvent(event)
            return
        if self.model.applying and not self._close_when_idle:
            event.ignore()
            dialog = fluentqt.ContentDialog(self.stack)
            dialog.setTitle("Stop applying and close?")
            dialog.setContent(w.label("Finished tasks are kept. Apply again later to finish.", wrap=True))
            dialog.setPrimaryButtonText("Stop and close")
            dialog.setCloseButtonText("Keep running")
            dialog.setDefaultButton(fluentqt.ContentDialog.ContentDialogButton.Close)

            def stop_and_close():
                self._close_when_idle = True
                self.model.run.view.stop()

            dialog.primaryButtonClicked.connect(stop_and_close)
            dialog.open()
            return
        self.model.save_draft()
        super().closeEvent(event)
