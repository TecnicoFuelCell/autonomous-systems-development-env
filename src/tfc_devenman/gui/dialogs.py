"""Dialogs: a form dialog with its own validated buttons, and the branch picker."""

from __future__ import annotations

from typing import Callable

import fluentqt
from fluentqt import FontRole
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QVBoxLayout, QWidget

from tfc_devenman.gui import widgets as w
from tfc_devenman.gui.workers import run_async
from tfc_devenman.modules.docker import list_branches


class FormDialog:
    """ContentDialog whose primary button stays disabled until validate() returns no error."""

    def __init__(self, parent: QWidget, title: str, primary: str, on_accept: Callable[[], None],
                 validate: Callable[[], str | None] | None = None, width: int = 520):
        self.dialog = fluentqt.ContentDialog(parent.window())
        self.dialog.setTitle(title)
        self.dialog.setButtonBarHeight(0)  # this dialog brings its own validated buttons
        self.width = width
        self.on_accept = on_accept
        self.validate_fn = validate
        self.body = QVBoxLayout()
        self.body.setSpacing(10)
        self.error = w.InlineError(0)
        self.primary = w.button(primary, style=w.ACCENT, on_click=self._accept)
        self.cancel = w.button("Cancel", on_click=self.dialog.close)
        content = QWidget()
        content.setFixedWidth(width - 80)  # fields never grow past the dialog
        content.setLayout(w.vbox(self.body, self.error, 8, w.hbox("stretch", self.cancel, self.primary, spacing=8),
                                 spacing=10))
        self.content = content

    def add_field(self, title: str, widget: QWidget, tooltip: str = "", stretch: bool = True) -> None:
        lab = w.label(title, FontRole.Body)
        if tooltip:
            lab.setToolTip(tooltip)
            widget.setToolTip(tooltip)
        widget.setMinimumHeight(max(widget.minimumHeight(), 32))
        self.body.addWidget(lab)
        if stretch:
            self.body.addWidget(widget)
        else:
            self.body.addLayout(w.hbox(widget, "stretch"))

    def add(self, widget_or_layout) -> None:
        if isinstance(widget_or_layout, QWidget):
            self.body.addWidget(widget_or_layout)
        else:
            self.body.addLayout(widget_or_layout)

    def revalidate(self) -> None:
        msg = self.validate_fn() if self.validate_fn else None
        self.error.set_text(msg)
        self.primary.setEnabled(msg is None)
        self._fit()

    def _fit(self) -> None:
        self.content.adjustSize()
        hint = self.content.minimumSizeHint().expandedTo(self.content.sizeHint())
        self.content.setMinimumHeight(hint.height())
        self.dialog.setFixedSize(self.width, hint.height() + 112)

    def _accept(self) -> None:
        if self.validate_fn and self.validate_fn():
            self.revalidate()
            return
        self.dialog.close()
        self.on_accept()

    def open(self) -> None:
        self.revalidate()
        self.dialog.setContent(self.content)  # after the fields exist, so the dialog measures them
        self.dialog.open()


def confirm(parent: QWidget, title: str, message: str, primary: str, on_yes: Callable[[], None]) -> None:
    dialog = fluentqt.ContentDialog(parent.window())
    dialog.setTitle(title)
    dialog.setContent(w.label(message, wrap=True))
    dialog.setPrimaryButtonText(primary)
    dialog.setCloseButtonText("Cancel")
    dialog.primaryButtonClicked.connect(on_yes)
    dialog.open()


def pick_branch(parent: QWidget, model, url: str, current: str, on_pick: Callable[[str], None]) -> None:
    """Search the repository's real branches (git ls-remote) in a command palette."""
    palette = fluentqt.CommandPalette(parent.window())
    palette.setPlaceholderText("Search branches")
    palette.setEmptyText("Loading branches…")
    actions: list[QAction] = []

    def fill(branches: list[str]) -> None:
        palette.clearCommands()
        actions.clear()
        for name in branches:
            action = QAction(name, palette)
            if name == current:
                action.setText(f"{name}  (current)")
            action.triggered.connect(lambda _=False, b=name: on_pick(b))
            actions.append(action)
        palette.addCommands(actions, "Branches")
        palette.setEmptyText("No branch matches")

    cached = model.branch_cache.get(url)
    if cached is not None:
        fill(cached)
    else:
        def done(result) -> None:
            branches, error_text = result
            if branches:
                model.branch_cache[url] = branches
                fill(branches)
            else:
                err = model.errors_catalog.describe("List branches", error_text or "No branches found")
                palette.setEmptyText(f"{err.title}. {err.fix}")

        run_async(lambda: list_branches(model.runner, url), done)
    _OPEN_PALETTES[id(palette)] = (palette, actions)
    palette.closed.connect(lambda: _OPEN_PALETTES.pop(id(palette), None))
    palette.open()


_OPEN_PALETTES: dict[int, tuple] = {}


def pick_workspace(parent: QWidget, model, url: str, branch: str, current: str, on_pick: Callable[[str], None],
                   local_repo=None) -> None:
    """Choose the ROS workspace from the folders that exist in this branch."""
    from tfc_devenman import repo_tree

    palette = fluentqt.CommandPalette(parent.window())
    palette.setPlaceholderText(f"Search folders in {branch}")
    palette.setEmptyText(f"Reading the folders in {branch}…")
    actions: list[QAction] = []

    def add(path: str, text: str, group: str) -> None:
        label = "Repository root (.)" if path == "." else path
        if text:
            label += f"  ·  {text}"
        if path == current:
            label += "  ·  current"
        action = QAction(label, palette)
        action.triggered.connect(lambda _=False, p=path: on_pick(p))
        actions.append(action)
        palette.addCommand(action, group, [path])

    def fill(tree) -> None:
        palette.clearCommands()
        actions.clear()
        suggested, others = repo_tree.candidates(tree)
        for c in suggested:
            add(c.path, c.hint, "Suggested")
        for d in others:
            add(d, "", "All folders")
        palette.setEmptyText("No folder matches")

    key = (url, branch)
    if key in model.tree_cache:
        fill(model.tree_cache[key])
    else:
        def done(result) -> None:
            tree, error_text = result
            if tree is not None:
                model.tree_cache[key] = tree
                fill(tree)
            else:
                err = model.errors_catalog.describe("Read branch", error_text or "Could not read the branch")
                palette.setEmptyText(f"{err.title}. {err.fix}")

        run_async(lambda: repo_tree.read_branch(model.runner, url, branch, local_repo), done)
    _OPEN_PALETTES[id(palette)] = (palette, actions)
    palette.closed.connect(lambda: _OPEN_PALETTES.pop(id(palette), None))
    palette.open()
