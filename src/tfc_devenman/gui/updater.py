"""Settings › About: a newer version, What's new, Download and install, then Restart."""

from __future__ import annotations

import fluentqt
from PySide6.QtCore import QObject, QProcess, Signal

from tfc_devenman import install, update
from tfc_devenman.gui import widgets as w
from tfc_devenman.gui.model import SetupModel
from tfc_devenman.gui.workers import run_async


class _Progress(QObject):
    changed = Signal(int, int)  # bytes done, total (emitted from the download thread)


class UpdateRow(w.SettingRow):
    """Shown when a newer release exists: download, install next to this version, restart."""

    def __init__(self, model: SetupModel, on_message, parent=None):
        super().__init__("update", "", parent=parent)
        self.model = model
        self._on_message = on_message
        self._state = "idle"  # idle | downloading | installed
        self.link = fluentqt.HyperlinkButton("What's new", update.RELEASES_PAGE)
        self.bar = w.FillBar(minimum=0, maximum=100, value=0)
        self.bar.setFixedWidth(160)
        self.bar.setVisible(False)
        self.button = w.button("Download and install", "update", w.ACCENT, on_click=self._primary)
        for widget in (self.link, self.bar, self.button):
            self.add_control(widget)
        self._progress = _Progress(self)
        self._progress.changed.connect(self._show_progress)
        model.update_changed.connect(self.sync)
        model.run_changed.connect(self.sync)
        self.sync()

    def sync(self) -> None:
        release = self.model.update_release
        self.setVisible(release is not None)
        if release is None:
            return
        self.link.setUrl(release.page)
        frozen = install.frozen()
        if self._state == "installed":
            self.title.setText(f"Version {release.version} is installed")
            self.button.setText("Restart now")
            self.button.setIconGlyph(w.glyph("retry"), 16)
        elif self._state == "downloading":
            self.title.setText(f"Downloading version {release.version}")
        else:
            self.title.setText(f"Version {release.version} is available")
            self.button.setText("Download and install")
            self.button.setIconGlyph(w.glyph("update"), 16)
        self.button.setVisible(frozen and self._state != "downloading")
        self.button.setEnabled(not self.model.applying)
        self.button.setToolTip("Available when the current apply finishes" if self.model.applying else "")
        if not frozen:
            self.title.setToolTip("Running from source: update with git pull.")

    def _primary(self) -> None:
        if self._state == "installed":
            self._restart()
            return
        release = self.model.update_release
        if release is None or self.model.applying:
            return
        self._state = "downloading"
        self.bar.setValue(0)
        self.bar.setVisible(True)
        self.sync()
        paths, progress = self.model.paths, self._progress

        def work():
            try:
                update.install_release(paths, release, lambda done, total: progress.changed.emit(done, total))
            except update.UpdateError as exc:
                return exc
            install.refresh_launchers(paths, self.model.runner, self.model.platform)
            return None

        run_async(work, self._installed,
                  lambda trace: self._installed(update.UpdateError("Update failed", trace.strip().splitlines()[-1])))

    def _show_progress(self, done: int, total: int) -> None:
        self.bar.setValue(done * 100 // total if total else 0)

    def _installed(self, error) -> None:
        self.bar.setVisible(False)
        if error is not None:
            self._state = "idle"
            self._on_message((w.SEV_ERROR, error.title, error.fix))
        else:
            self._state = "installed"
            self._on_message((w.SEV_SUCCESS, "Update installed", "Restart the app to use the new version."))
        self.sync()

    def _restart(self) -> None:
        if QProcess.startDetached(str(install.app_script(self.model.paths)), []):
            self.window().close()
        else:
            self._on_message((w.SEV_ERROR, "Could not restart", "Open the app again from the app menu."))
