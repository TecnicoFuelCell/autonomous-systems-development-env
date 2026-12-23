"""Start screen: system check, then Start with recommended settings or Import."""

from __future__ import annotations

import fluentqt
from fluentqt import FontRole
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QVBoxLayout, QWidget

from tfc_devenman import nvidia
from tfc_devenman.errors import FriendlyError
from tfc_devenman.gui import installer, theme, widgets as w
from tfc_devenman.gui.model import SetupModel
from tfc_devenman.gui.workers import run_async
from tfc_devenman.modules import checks as checks_mod


def command_box(cmd: str) -> fluentqt.Card:
    box = fluentqt.Card()
    text = w.label(cmd, wrap=True)  # long commands wrap instead of being cut off
    text.setFont(theme.mono_font(13))
    text.setTextInteractionFlags(Qt.TextSelectableByMouse)
    lay = w.hbox(spacing=8, margins=(12, 6, 4, 6))
    lay.addWidget(text, 1)
    lay.addWidget(w.icon_button("copy", "Copy command", lambda: QGuiApplication.clipboard().setText(cmd)))
    box.setLayout(lay)
    return box


class StartPage(QWidget):
    start_requested = Signal()
    import_requested = Signal(str)

    def __init__(self, model: SetupModel, parent=None):
        super().__init__(parent)
        self.model = model
        self.checked = False
        outer = QHBoxLayout(self)
        outer.addStretch(1)
        body = QWidget()
        body.setMaximumWidth(660)
        body.setMinimumWidth(520)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 40, 0, 24)
        lay.setSpacing(12)
        lay.addLayout(w.hbox(w.BrandMark(40), 8, w.label("Set up your environment", FontRole.Title), "stretch"))
        lay.addSpacing(8)
        self.banner = QVBoxLayout()
        lay.addLayout(self.banner)

        card = fluentqt.Card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(0, 4, 0, 4)
        cl.setSpacing(0)
        self.chips = w.hbox(spacing=10)
        self.again = w.button("Check again", "retry", w.SUBTLE, on_click=self.run_checks)
        cl.addLayout(w.hbox(w.label("System check", FontRole.BodyStrong), "stretch", self.chips, 8, self.again,
                            spacing=10, margins=(16, 6, 12, 6)))
        cl.addWidget(fluentqt.Divider(Qt.Horizontal))
        self.rows = QVBoxLayout()
        self.rows.setSpacing(0)
        cl.addLayout(self.rows)
        lay.addWidget(card)
        lay.addSpacing(8)

        self.start = fluentqt.CompoundButton("Start with recommended settings", "Folders, repositories and shortcuts")
        self.start.setIconGlyph(w.glyph("start"), 20)
        self.start.setFluentStyle(w.ACCENT)
        self.start.clicked.connect(lambda *_: self.start_requested.emit())
        self.imp = fluentqt.CompoundButton("Import settings", "A .tfc.json file from another machine")
        self.imp.setIconGlyph(w.glyph("import"), 20)
        self.imp.clicked.connect(lambda *_: self._import())
        lay.addLayout(w.hbox(self.start, self.imp, spacing=12))
        self.hint = w.label("", FontRole.Caption, w.TERTIARY)
        lay.addWidget(self.hint)
        lay.addStretch(1)
        outer.addWidget(body, 3)
        outer.addStretch(1)
        if model.load_error:
            self.banner.addWidget(w.info_bar(w.SEV_ERROR, "Settings file is broken",
                                             "Starting from the recommended settings. " + model.load_error))
        self.install_box = QVBoxLayout()
        lay.insertLayout(lay.indexOf(card), self.install_box)
        bar = installer.offer_bar(model, self._installed)
        if bar is not None:
            self.install_box.addWidget(bar)

    def _installed(self, notice) -> None:
        w.clear_layout(self.install_box)
        self.install_box.addWidget(w.info_bar(*notice))

    def showEvent(self, event):
        super().showEvent(event)
        if not self.checked:
            self.checked = True
            self.run_checks()

    def _row(self, status: str, title: str, detail: QWidget | None = None) -> QWidget:
        row = QWidget()
        col = QVBoxLayout(row)
        col.setContentsMargins(16, 10, 16, 10)
        col.setSpacing(6)
        col.addLayout(w.hbox(w.StatusIcon(status, 20), w.label(title), "stretch", spacing=12))
        if detail is not None:
            holder = QHBoxLayout()
            holder.setContentsMargins(36, 0, 0, 0)
            holder.addWidget(detail)
            col.addLayout(holder)
        return row

    def run_checks(self) -> None:
        w.clear_layout(self.rows)
        w.clear_layout(self.chips)
        self.rows.addWidget(self._row("running", "Checking Docker, the NVIDIA toolkit, git and SSH access…"))
        self.start.setEnabled(False)
        self.imp.setEnabled(False)
        self.again.setEnabled(False)
        self.hint.setText("")
        m = self.model
        repos = m.resolved.enabled_repos
        run_async(lambda: checks_mod.run_checks(m.runner, m.errors_catalog, m.platform, repos),
                  self._show_checks, lambda trace: self._show_checks([]))

    def _detail(self, check) -> QWidget | None:
        err = check.error
        if err is None:
            return None
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        line = w.hbox(spacing=8)
        line.addWidget(w.label(err.fix, FontRole.Caption, w.SECONDARY, wrap=True), 1)
        help_link = fluentqt.HyperlinkButton("How to fix", err.help_url) if err.help_url else None
        if help_link and not check.action:
            line.addWidget(help_link)
        lay.addLayout(line)
        if err.command:
            lay.addWidget(command_box(err.command))
        if check.action == "nvidia-setup":
            button = w.button("Set up Docker for NVIDIA", style=w.ACCENT)
            button.setToolTip("Asks for your password, then sets Docker up and restarts it")
            button.clicked.connect(lambda *_: self._nvidia_setup(button))
            actions = w.hbox(button, spacing=8)
            if help_link:
                actions.addWidget(help_link)
            actions.addStretch(1)
            lay.addLayout(actions)
        return box

    def _show_checks(self, results) -> None:
        w.clear_layout(self.rows)
        failed = [c for c in results if c.status == "failed"]
        passed = [c for c in results if c.status != "failed"]
        for i, c in enumerate(failed + passed):
            if i:
                self.rows.addWidget(fluentqt.Divider(Qt.Horizontal))
            self.rows.addWidget(self._row(c.status, c.title, self._detail(c)))
        if passed:
            self.chips.addWidget(w.CountChip("done", len(passed)))
        if failed:
            self.chips.addWidget(w.CountChip("failed", len(failed)))
        blocking = checks_mod.blocking_failures(results)
        ok = not blocking and bool(results)
        self.start.setEnabled(ok)
        self.imp.setEnabled(ok)
        self.again.setEnabled(True)
        self.hint.setText("" if ok else f"Fix the {len(blocking)} failed check{'s' if len(blocking) != 1 else ''} to continue.")

    def _nvidia_setup(self, button) -> None:
        button.setEnabled(False)
        button.setText("Setting up…")
        runner = self.model.runner
        run_async(lambda: nvidia.set_up(runner), self._nvidia_done,
                  lambda trace: self._nvidia_done(FriendlyError("Docker was not set up",
                                                                trace.strip().splitlines()[-1])))

    def _nvidia_done(self, err) -> None:
        w.clear_layout(self.banner)
        if err is None:
            self.banner.addWidget(w.info_bar(w.SEV_SUCCESS, "Docker is set up for NVIDIA GPUs"))
        else:
            self.banner.addWidget(w.info_bar(w.SEV_WARNING, err.title, err.fix))
        self.run_checks()

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import settings", str(self.model.paths.home),
                                              "tfc-devenman settings (*.tfc.json *.json)")
        if path:
            self.import_requested.emit(path)
