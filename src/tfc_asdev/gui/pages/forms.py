"""Settings forms shared by the wizard steps and the management pages.

Edits go straight to the model (validated as the user types); the model's
changed signal refreshes values that are not being edited and inline errors.
"""

from __future__ import annotations

import fluentqt
from fluentqt import FontRole
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QVBoxLayout, QWidget

from tfc_asdev.gui import widgets as w
from tfc_asdev.gui.model import SetupModel

FOLDER_NAMES = {"code": "Repositories", "data": "Data", "logs": "Logs", "rosbags": "Rosbags", "models": "Models"}


def line_edit(text: str = "", width: int | None = None, placeholder: str = "") -> fluentqt.LineEdit:
    e = fluentqt.LineEdit()
    e.setText(text)
    if width:
        e.setMinimumWidth(width)
    if placeholder:
        e.setPlaceholderText(placeholder)
    return e


def sync_text(edit, value: str) -> None:
    if not edit.hasFocus() and edit.text() != value:
        edit.setText(value)


class ListCard(fluentqt.Card):
    """Rows separated by dividers inside one card."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = QVBoxLayout(self)
        self.rows.setContentsMargins(0, 4, 0, 4)
        self.rows.setSpacing(0)

    def add_row(self, widget: QWidget) -> None:
        if self.rows.count():
            self.rows.addWidget(fluentqt.Divider(Qt.Horizontal))
        self.rows.addWidget(widget)

    def clear(self) -> None:
        w.clear_layout(self.rows)


class Form(QWidget):
    def __init__(self, model: SetupModel, parent=None):
        super().__init__(parent)
        self.model = model
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setSpacing(12)
        model.changed.connect(self.refresh)

    def refresh(self) -> None:
        pass


# --------------------------------------------------------------------------
# Workspace: folders + repositories
# --------------------------------------------------------------------------

class WorkspaceForm(Form):
    def __init__(self, model: SetupModel, parent=None):
        super().__init__(model, parent)
        L = self.layout_
        L.addLayout(w.section_header("Folders"))
        self.root_edit = line_edit(width=320)
        self.root_edit.textEdited.connect(lambda t: model.set("layout.root", t))
        browse = w.icon_button("browse", "Choose folder", self._browse_root)
        self.root_row = w.SettingRow("folder", "Root folder", tooltip="Everything is created inside this folder")
        self.root_row.add_control(self.root_edit)
        self.root_row.add_control(browse)
        L.addWidget(self.root_row)

        self.folder_card = ListCard()
        self.folder_edits: dict[str, fluentqt.LineEdit] = {}
        self.folder_errors: dict[str, w.InlineError] = {}
        self.folder_resets: dict[str, fluentqt.Button] = {}
        for key, name in FOLDER_NAMES.items():
            edit = line_edit()
            edit.textEdited.connect(lambda t, k=key: model.set(f"layout.{k}", t))
            reset = w.icon_button("reset", "Use the recommended folder", lambda k=key: model.reset(f"layout.{k}"))
            err = w.InlineError(34)
            name_label = w.label(name)
            name_label.setMinimumWidth(110)
            row = w.widget_of(w.vbox(
                w.hbox(w.Icon("folder", 20), 6, name_label, edit, reset, spacing=8),
                err, spacing=2, margins=(16, 8, 12, 8)))
            self.folder_edits[key], self.folder_errors[key], self.folder_resets[key] = edit, err, reset
            self.folder_card.add_row(row)
        L.addWidget(self.folder_card)

        L.addSpacing(8)
        L.addLayout(w.section_header("Repositories"))
        self.repo_card = ListCard()
        L.addWidget(self.repo_card)
        self._repo_ids: list[str] = []
        self.repo_widgets: dict[str, tuple] = {}
        self.refresh()

    def _browse_root(self) -> None:
        start = str(self.model.resolved.layout.get("root", self.model.paths.home))
        path = QFileDialog.getExistingDirectory(self, "Choose the root folder", start)
        if path:
            self.model.set("layout.root", self.model.paths.short(path))

    def _build_repos(self) -> None:
        self.repo_card.clear()
        self.repo_widgets.clear()
        for repo in self.model.resolved.repos:
            toggle = fluentqt.ToggleSwitch(isOn=repo.enabled, onContent="", offContent="")
            toggle.toggled.connect(lambda on, r=repo.id: self._set_repo(r, "enabled", bool(on)))
            name = w.label(repo.id)
            tip = f"{repo.folder}\n{repo.url}"
            if repo.id in ("core", "io"):
                tip += "\nSeparate copy: vehicle and simulation also contain it as a submodule."
            name.setToolTip(tip)
            branch = line_edit(width=180, placeholder="branch")
            branch.setToolTip("Branch to clone")
            branch.textEdited.connect(lambda t, r=repo.id: self._set_repo(r, "branch", t))
            err = w.InlineError(56)
            row = w.widget_of(w.vbox(
                w.hbox(toggle, 8, w.Icon("repo", 20), name, "stretch", branch, spacing=8),
                err, spacing=2, margins=(16, 8, 16, 8)))
            self.repo_widgets[repo.id] = (toggle, branch, err)
            self.repo_card.add_row(row)
        self._repo_ids = [r.id for r in self.model.resolved.repos]

    def _set_repo(self, repo_id: str, field: str, value) -> None:
        repo = self.model.resolved.repo(repo_id)
        if repo is None:
            return
        if repo.extra:
            extras = list(self.model.get("repos.extra", []) or [])
            for e in extras:
                if e.get("id") == repo_id:
                    e[field] = value
            self.model.set("repos.extra", extras)
        else:
            self.model.set(f"repos.{repo_id}.{field}", value)

    def refresh(self) -> None:
        m = self.model
        sync_text(self.root_edit, str(m.get("layout.root", "")))
        self.root_row.set_error(m.issue_at("layout.root"))
        for key, edit in self.folder_edits.items():
            sync_text(edit, str(m.get(f"layout.{key}", "")))
            self.folder_errors[key].set_text(m.issue_at(f"layout.{key}"))
            self.folder_resets[key].setVisible(m.is_customized(f"layout.{key}"))
        if [r.id for r in m.resolved.repos] != self._repo_ids:
            self._build_repos()
        for repo in m.resolved.repos:
            toggle, branch, err = self.repo_widgets[repo.id]
            if toggle.isOn() != repo.enabled:
                toggle.setIsOn(repo.enabled)
            sync_text(branch, repo.branch_for(m.resolved.platform))
            branch.setEnabled(repo.enabled)
            issues = [i.message for i in m.issues_under(f"repos.{repo.id}")]
            err.set_text(issues[0] if issues else None)


# --------------------------------------------------------------------------
# Docker: platform, container, mounts
# --------------------------------------------------------------------------

PLATFORM_CHOICES = [("auto", "Automatic"), ("desktop", "Desktop (x86_64)"), ("jetson", "Jetson (aarch64)")]


class DockerForm(Form):
    def __init__(self, model: SetupModel, parent=None):
        super().__init__(model, parent)
        L = self.layout_
        self.platform = fluentqt.ComboBox()
        self.platform.setMinimumWidth(220)
        detected = model.platform.label
        for key, text in PLATFORM_CHOICES:
            self.platform.addItem(f"Automatic ({detected})" if key == "auto" else text, key)
        self.platform.currentIndexChanged.connect(
            lambda i: model.set("platform", self.platform.itemData(i)) if i >= 0 else None)
        self.platform_row = w.SettingRow("desktop", "Platform", self.platform)
        L.addWidget(self.platform_row)

        self.name = line_edit(width=220)
        self.name.textEdited.connect(lambda t: model.set("container.name", t))
        self.name_row = w.SettingRow("docker", "Container name", self.name)
        L.addWidget(self.name_row)

        self.enter = fluentqt.ComboBox()
        self.enter.setMinimumWidth(220)
        self.enter.currentIndexChanged.connect(self._enter_changed)
        self.enter_row = w.SettingRow("enter", "tfc enter opens", self.enter,
                                      tooltip="Where tfc enter (and the desktop launcher) opens the container")
        L.addWidget(self.enter_row)

        L.addSpacing(8)
        self.mount_chip_holder = w.hbox(spacing=0)
        L.addLayout(w.section_header("Folders in the container", self.mount_chip_holder,
                                     w.button("Add folder", "add", w.SUBTLE, on_click=self._add_mount)))
        self.mount_card = ListCard()
        L.addWidget(self.mount_card)
        self._mount_count = -1
        self.mount_widgets: list[tuple] = []
        self._enter_items: list[str] = []
        self.refresh()

    def _enter_changed(self, index: int) -> None:
        if index >= 0 and self.enter.itemData(index):
            self.model.set("container.default_enter", self.enter.itemData(index))

    def _mounts(self) -> list[dict]:
        return [dict(m) for m in (self.model.get("container.mounts", []) or [])]

    def _set_mount(self, index: int, field: str, value) -> None:
        mounts = self._mounts()
        if index < len(mounts):
            mounts[index][field] = value
            self.model.set("container.mounts", mounts)

    def _add_mount(self) -> None:
        mounts = self._mounts()
        mounts.append({"host": "${data}/new", "container": "/data/new", "read_only": False})
        self.model.set("container.mounts", mounts)

    def _remove_mount(self, index: int) -> None:
        mounts = self._mounts()
        if index < len(mounts):
            mounts.pop(index)
            self.model.set("container.mounts", mounts)

    def _build_mounts(self, count: int) -> None:
        self.mount_card.clear()
        self.mount_widgets.clear()
        for i in range(count):
            host = line_edit()
            host.setToolTip("Folder on this computer (${root}, ${code}, ${data}... refer to your folders)")
            host.textEdited.connect(lambda t, k=i: self._set_mount(k, "host", t))
            target = line_edit()
            target.setFont(w.theme.mono_font(13))
            target.setToolTip("Path inside the container")
            target.textEdited.connect(lambda t, k=i: self._set_mount(k, "container", t))
            ro = fluentqt.CheckBox("Read-only")
            ro.toggled.connect(lambda on, k=i: self._set_mount(k, "read_only", bool(on)))
            delete = w.icon_button("delete", "Remove this folder", lambda k=i: self._remove_mount(k))
            err = w.InlineError(34)
            row = w.widget_of(w.vbox(
                w.hbox(w.Icon("folder", 20), host, w.Icon("arrow_right", 16, "textSecondary"), target, ro, delete,
                       spacing=8),
                err, spacing=2, margins=(16, 8, 12, 8)))
            self.mount_widgets.append((host, target, ro, err))
            self.mount_card.add_row(row)
        self._mount_count = count

    def refresh(self) -> None:
        m = self.model
        idx = next((i for i, (k, _) in enumerate(PLATFORM_CHOICES) if k == m.get("platform", "auto")), 0)
        if self.platform.currentIndex() != idx:
            self.platform.blockSignals(True)
            self.platform.setCurrentIndex(idx)
            self.platform.blockSignals(False)
        self.platform_row.set_error(m.issue_at("platform"))
        sync_text(self.name, str(m.get("container.name", "")))
        self.name_row.set_error(m.issue_at("container.name"))

        ids = [r.id for r in m.resolved.enabled_repos]
        current = m.get("container.default_enter", "")
        if ids != self._enter_items:
            self.enter.blockSignals(True)
            self.enter.clear()
            for rid in ids:
                self.enter.addItem(rid, rid)
            self._enter_items = ids
            self.enter.blockSignals(False)
        self.enter.blockSignals(True)
        self.enter.setCurrentIndex(ids.index(current) if current in ids else -1)
        self.enter.blockSignals(False)
        self.enter_row.set_error(m.issue_at("container.default_enter"))

        mounts = self._mounts()
        if len(mounts) != self._mount_count:
            self._build_mounts(len(mounts))
        mount_issues = m.issues_under("container.mounts")
        for i, (host, target, ro, err) in enumerate(self.mount_widgets):
            sync_text(host, str(mounts[i].get("host", "")))
            sync_text(target, str(mounts[i].get("container", "")))
            ro.blockSignals(True)
            ro.setChecked(bool(mounts[i].get("read_only", False)))
            ro.blockSignals(False)
            msgs = [iss.message for iss in mount_issues if iss.path.startswith(f"container.mounts[{i}]")]
            err.set_text(msgs[0] if msgs else None)
        w.clear_layout(self.mount_chip_holder)
        errors = [iss for iss in mount_issues if iss.path.startswith("container.mounts[")]
        if errors:
            self.mount_chip_holder.addWidget(w.CountChip("failed", len(errors)))


# --------------------------------------------------------------------------
# Shortcuts: shell integration, aliases, desktop launcher
# --------------------------------------------------------------------------

class ShortcutsForm(Form):
    def __init__(self, model: SetupModel, parent=None):
        super().__init__(model, parent)
        L = self.layout_
        self.shell = fluentqt.ToggleSwitch(onContent="On", offContent="Off")
        self.shell.toggled.connect(lambda on: model.set("shell.enabled", bool(on)))
        L.addWidget(w.SettingRow("shortcuts", "Terminal shortcuts", self.shell,
                                 tooltip="Installs the tfc command and adds your aliases to ~/.bashrc"))
        self.alias_header = w.section_header("Aliases", w.button("Add alias", "add", w.SUBTLE, on_click=self._add_alias))
        self.alias_header_widget = w.widget_of(self.alias_header)
        L.addWidget(self.alias_header_widget)
        self.alias_card = ListCard()
        L.addWidget(self.alias_card)
        self._alias_keys: list[str] = []
        self.alias_widgets: dict[str, tuple] = {}

        L.addSpacing(8)
        self.desktop = fluentqt.ToggleSwitch(onContent="On", offContent="Off")
        self.desktop.toggled.connect(lambda on: model.set("desktop.enabled", bool(on)))
        L.addWidget(w.SettingRow("launcher", "Desktop launcher", self.desktop,
                                 tooltip="App menu entry that opens a terminal inside the container"))
        self.on_desktop = fluentqt.ToggleSwitch(onContent="On", offContent="Off")
        self.on_desktop.toggled.connect(lambda on: model.set("desktop.on_desktop", bool(on)))
        self.on_desktop_row = w.SettingRow("desktop", "Also on the desktop", self.on_desktop)
        L.addWidget(self.on_desktop_row)
        self.refresh()

    def _aliases(self) -> dict:
        return dict(self.model.get("shell.aliases", {}) or {})

    def _add_alias(self) -> None:
        aliases = self._aliases()
        n = 1
        while f"alias{n}" in aliases:
            n += 1
        aliases[f"alias{n}"] = "tfc enter simulation"
        self.model.set("shell.aliases", aliases)

    def _rename(self, old: str, new: str) -> None:
        aliases = self._aliases()
        if old in aliases and new and new not in aliases:
            items = [(new if k == old else k, v) for k, v in aliases.items()]
            self.model.set("shell.aliases", dict(items))

    def _set_command(self, name: str, command: str) -> None:
        aliases = self._aliases()
        aliases[name] = command
        self.model.set("shell.aliases", aliases)

    def _remove(self, name: str) -> None:
        aliases = self._aliases()
        aliases.pop(name, None)
        self.model.set("shell.aliases", aliases)

    def _build_aliases(self, keys: list[str]) -> None:
        self.alias_card.clear()
        self.alias_widgets.clear()
        for key in keys:
            name = line_edit(key, width=140)
            name.editingFinished.connect(lambda k=key, e=name: self._rename(k, e.text().strip()))
            command = line_edit()
            command.setFont(w.theme.mono_font(13))
            command.textEdited.connect(lambda t, k=key: self._set_command(k, t))
            delete = w.icon_button("delete", "Remove this alias", lambda k=key: self._remove(k))
            err = w.InlineError(34)
            row = w.widget_of(w.vbox(w.hbox(w.Icon("alias", 20), name, w.label("="), command, delete, spacing=8),
                                     err, spacing=2, margins=(16, 8, 12, 8)))
            self.alias_widgets[key] = (name, command, err)
            self.alias_card.add_row(row)
        self._alias_keys = keys

    def refresh(self) -> None:
        m = self.model
        shell_on = bool(m.get("shell.enabled", True))
        if self.shell.isOn() != shell_on:
            self.shell.setIsOn(shell_on)
        aliases = self._aliases()
        if list(aliases) != self._alias_keys:
            self._build_aliases(list(aliases))
        for key, (name, command, err) in self.alias_widgets.items():
            sync_text(command, aliases.get(key, ""))
            err.set_text(m.issue_at(f"shell.aliases.{key}"))
        self.alias_header_widget.setVisible(shell_on)
        self.alias_card.setVisible(shell_on and bool(aliases))
        desk = bool(m.get("desktop.enabled", False))
        if self.desktop.isOn() != desk:
            self.desktop.setIsOn(desk)
        on_desk = bool(m.get("desktop.on_desktop", False))
        if self.on_desktop.isOn() != on_desk:
            self.on_desktop.setIsOn(on_desk)
        self.on_desktop_row.setEnabled(desk)
