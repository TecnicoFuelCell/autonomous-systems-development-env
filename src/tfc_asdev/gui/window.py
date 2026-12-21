"""Main window: title bar (mark, text size, theme) and routing between start, wizard and management."""

from __future__ import annotations

import json
import time

import fluentqt
from fluentqt import FontRole
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QStackedWidget, QVBoxLayout, QWidget

from tfc_asdev import config as cfg
from tfc_asdev.gui import theme, widgets as w
from tfc_asdev.gui.model import SetupModel
from tfc_asdev.gui.pages.manage import ManagePage
from tfc_asdev.gui.pages.start import StartPage
from tfc_asdev.gui.pages.wizard import REVIEW, WizardPage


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


class MainWindow(fluentqt.Window):
    """Pass a model to open directly, or call show_splash() and attach(model) when startup work is done."""

    SPLASH_MIN_SECONDS = 0.8

    def __init__(self, model: SetupModel | None = None, demo: bool = False):
        super().__init__()
        self.model: SetupModel | None = None
        self.setWindowTitle("TFC Autonomous Systems")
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
        title = QWidget()
        title.setLayout(w.hbox(self.mark, 6, w.label("TFC Autonomous Systems", FontRole.BodyStrong),
                               self.context, "stretch", self.text_btn, self.theme_btn,
                               spacing=4, margins=(14, 0, 8, 0)))
        tb.setContentWidget(title)
        self._title = title

        self.stack = QStackedWidget()
        self.setContentWidget(self.stack)
        # FluentQt's Linux frame sets a resize cursor on the whole window from its edge
        # zones and can miss the leave event; explicit cursors keep it out of the content.
        for widget in (tb, title, self.stack):
            widget.setCursor(Qt.ArrowCursor)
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
        self._splash_started = 0.0
        self._pending_ui: dict = {}
        self._startup_ui: dict = {}
        if model is not None:
            self.attach(model)

    # ---------------------------------------------------------------- startup
    def show_splash(self) -> None:
        splash = fluentqt.SplashScreen(self.stack)
        splash.setIcon(w.brand_icon(128))
        splash.setTitle("TFC Autonomous Systems")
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
        busy = any(v is not None and v.review.busy for v in (self.wizard, self.manage))
        if busy:
            event.ignore()
            dialog = fluentqt.ContentDialog(self.stack)
            dialog.setTitle("Setup is still running")
            dialog.setContent(w.label("Stop it and close? Finished tasks are kept.", wrap=True))
            dialog.setPrimaryButtonText("Stop and close")
            dialog.setCloseButtonText("Keep running")

            def stop_and_close():
                self.model.runner.cancel()
                for v in (self.wizard, self.manage):
                    if v is not None:
                        v.review.state = "failed"
                self.close()

            dialog.primaryButtonClicked.connect(stop_and_close)
            dialog.open()
            return
        self.model.save_draft()
        super().closeEvent(event)
