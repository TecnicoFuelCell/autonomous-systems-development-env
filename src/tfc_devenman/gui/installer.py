"""Install the downloaded app for this user, or remove it, from the app itself."""

from __future__ import annotations

from typing import Callable

import fluentqt
from PySide6.QtWidgets import QWidget

from tfc_devenman import APP_NAME, __version__, install
from tfc_devenman.gui import widgets as w
from tfc_devenman.gui.model import SetupModel
from tfc_devenman.gui.workers import run_async
from tfc_devenman.runner import SystemRunner

Notice = tuple  # (severity, title, message)


def offer(model: SetupModel) -> str | None:
    """'install' / 'update' for a downloaded copy on a real machine (never in demo mode)."""
    if not isinstance(model.runner, SystemRunner):
        return None
    return install.offer(model.paths)


def offer_bar(model: SetupModel, on_done: Callable[[Notice], None]) -> QWidget | None:
    kind = offer(model)
    if kind is None:
        return None
    if kind == "install":
        title, message = "Install for this user", f"Adds {APP_NAME} to the app menu."
    else:
        title, message = f"Install version {__version__}", f"Version {install.installed_version(model.paths)} is installed."
    button = w.button("Install", style=w.ACCENT)

    def start() -> None:
        button.setEnabled(False)
        button.setText("Installing…")
        run_install(model, on_done)

    button.clicked.connect(lambda *_: start())
    return w.info_bar(w.SEV_INFO, title, message, button)


def run_install(model: SetupModel, on_done: Callable[[Notice], None]) -> None:
    paths, runner, platform = model.paths, model.runner, model.platform

    def work() -> Notice:
        try:
            done = install.install(paths)
        except install.InstallError as exc:
            return w.SEV_ERROR, exc.title, exc.fix
        install.refresh_launchers(paths, runner, platform)
        return w.SEV_SUCCESS, f"Installed version {done.version}", "Open it from the app menu next time."

    run_async(work, on_done, lambda trace: on_done((w.SEV_ERROR, "Install failed", trace.strip().splitlines()[-1])))


def confirm_uninstall(parent: QWidget, model: SetupModel, on_done: Callable[[Notice], None]) -> None:
    dialog = fluentqt.ContentDialog(parent.window())
    dialog.setTitle("Uninstall tfc-devenman?")
    dialog.setContent(w.label("Removes the app and its shortcuts. Your settings, repositories and container stay.",
                              wrap=True))
    dialog.setPrimaryButtonText("Uninstall")
    dialog.setCloseButtonText("Cancel")
    dialog.setDefaultButton(fluentqt.ContentDialog.ContentDialogButton.Close)

    def work() -> Notice:
        try:
            install.uninstall(model.paths)
        except install.InstallError as exc:
            return w.SEV_ERROR, exc.title, exc.fix
        return w.SEV_SUCCESS, "Uninstalled", "Close the app to finish."

    dialog.primaryButtonClicked.connect(lambda: run_async(work, on_done))
    dialog.open()


def installed_here(model: SetupModel) -> bool:
    """The app is installed and can be uninstalled from here."""
    return install.frozen() and install.installed_version(model.paths) is not None
