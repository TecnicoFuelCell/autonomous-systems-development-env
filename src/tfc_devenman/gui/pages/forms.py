"""Settings forms shared by the wizard steps and the management pages.

Edits go straight to the model (validated as the user types); the model's
changed signal refreshes values that are not being edited and inline errors.
"""

from __future__ import annotations

import posixpath
import re

import fluentqt
from fluentqt import FontRole
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QVBoxLayout, QWidget

from tfc_devenman import config as cfg
from tfc_devenman.gui import widgets as w
from tfc_devenman.gui.dialogs import FormDialog, confirm, pick_branch, pick_workspace
from tfc_devenman.gui.model import SetupModel

NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
REPO_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def line_edit(text: str = "", width: int | None = None, placeholder: str = "") -> fluentqt.LineEdit:
    e = fluentqt.LineEdit()
    e.setText(text)
    e.setCursorPosition(0)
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
# Folder helpers
# --------------------------------------------------------------------------

def folder_paths(layout: dict) -> dict[str, str]:
    """Folder key -> path relative to the root folder (root itself -> '')."""
    nodes = {n.key: n for n in cfg.folder_tree(layout)}
    out: dict[str, str] = {}
    for key, node in nodes.items():
        parts, cur = [], node
        while cur is not None and cur.parent is not None:
            parts.append(cur.name)
            cur = nodes.get(cur.parent)
        out[key] = "/".join(reversed(parts))
    return out


def mounts_by_folder(model: SetupModel) -> dict[str, str]:
    out = {}
    for m in model.get("container.mounts", []) or []:
        match = re.fullmatch(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", str(m.get("host", "")))
        if match:
            out[match.group(1)] = m.get("container", "")
    return out


# --------------------------------------------------------------------------
# Workspace: folder tree + repositories
# --------------------------------------------------------------------------

class WorkspaceForm(Form):
    def __init__(self, model: SetupModel, parent=None):
        super().__init__(model, parent)
        L = self.layout_
        L.addLayout(w.section_header("Folders", w.button("Add folder", "add", w.SUBTLE,
                                                          on_click=lambda: self._add_folder(None))))
        self.folder_card = ListCard()
        L.addWidget(self.folder_card)
        self.folder_error = w.InlineError(0)
        L.addWidget(self.folder_error)
        self._folder_sig = None

        L.addSpacing(8)
        L.addLayout(w.section_header("Repositories", w.button("Add repository", "add", w.SUBTLE,
                                                               on_click=lambda: self._repo_dialog(None))))
        self.clone_notice = QVBoxLayout()
        L.addLayout(self.clone_notice)
        self.repo_card = ListCard()
        L.addWidget(self.repo_card)
        self._repo_sig = None
        self.refresh()

    # ---------------------------------------------------------------- folders
    def _layout(self) -> dict:
        return dict(self.model.get("layout", {}) or {})

    def _build_folders(self) -> None:
        self.folder_card.clear()
        layout = self._layout()
        mounts = mounts_by_folder(self.model)
        resolved = self.model.resolved.layout
        for node in cfg.folder_tree(layout):
            self.folder_card.add_row(self._folder_row(node, mounts.get(node.key), resolved.get(node.key)))

    def _folder_row(self, node: cfg.FolderNode, mounted: str | None, path) -> QWidget:
        is_root = node.key == "root"
        required = node.key in cfg.REQUIRED_FOLDERS
        name = self.model.paths.short(path) if (is_root and path) else node.name
        title = w.label(name, FontRole.BodyStrong if is_root else FontRole.Body)
        info = cfg.FOLDER_INFO.get(node.key, "")
        tip = "\n".join(x for x in (info, self.model.paths.short(path) if path else "",
                                    f"Inside the container: {mounted}" if mounted else "") if x)
        row = w.HoverRow(tip)
        lay = w.hbox(node.depth * 28, w.Icon("folder", 20), title, "stretch", spacing=8, margins=(16, 8, 8, 8))
        if mounted:
            badge = w.label(mounted, FontRole.Caption, w.SECONDARY)
            badge.setFont(w.theme.mono_font(12))
            badge.setToolTip("Path inside the container")
            lay.addWidget(w.Icon("arrow_right", 16, "textSecondary"))
            lay.addWidget(badge)
        if is_root:
            lay.addWidget(w.icon_button("browse", "Choose the root folder", self._browse_root))
        lay.addWidget(w.icon_button("add", "Add a folder inside", lambda k=node.key: self._add_folder(k)))
        if not is_root:
            lay.addWidget(w.icon_button("edit", "Rename", lambda n=node: self._rename_folder(n)))
        remove = w.icon_button("delete", "Required" if required else "Remove", lambda n=node: self._remove_folder(n))
        remove.setEnabled(not required)
        lay.addWidget(remove)
        row.setLayout(lay)
        return row

    def _browse_root(self) -> None:
        start = str(self.model.resolved.layout.get("root", self.model.paths.home))
        path = QFileDialog.getExistingDirectory(self, "Choose the root folder", start)
        if path:
            self.model.set("layout.root", self.model.paths.short(path))

    def _add_folder(self, parent_key: str | None) -> None:
        layout = self._layout()
        rel = folder_paths(layout)
        nodes = cfg.folder_tree(layout)
        parent = fluentqt.ComboBox()
        for n in nodes:
            parent.addItem(("    " * n.depth) + (rel[n.key] or "Root folder"), n.key)
        default_parent = parent_key or ("data" if "data" in layout else "root")
        parent.setCurrentIndex(max(0, parent.findData(default_parent)))
        name = line_edit(placeholder="maps")
        mount = fluentqt.CheckBox("Also available inside the container")
        mount.setChecked(True)
        target = line_edit("/data/")
        target.setFont(w.theme.mono_font(13))
        edited = {"target": False}

        def name_changed(text: str) -> None:
            if not edited["target"]:
                target.setText(f"/data/{text.strip()}")
            dlg.revalidate()

        def validate() -> str | None:
            n = name.text().strip()
            if not n:
                return "Enter a folder name"
            if not NAME_RE.match(n):
                return "Use letters, numbers, ., - or _"
            p = parent.currentData()
            if any(x.parent == p and x.name == n for x in nodes):
                return f"{n} already exists there"
            if mount.isChecked():
                t = target.text().strip()
                if not t.startswith("/"):
                    return "The container path must start with /"
                if any(m.get("container") == t for m in self.model.get("container.mounts", []) or []):
                    return f"{t} is already used in the container"
            return None

        def accept() -> None:
            key = cfg.new_folder_key(layout, name.text())
            new_layout = dict(layout)
            new_layout[key] = f"${{{parent.currentData()}}}/{name.text().strip()}"
            values = {"layout": new_layout}
            if mount.isChecked():
                mounts = [dict(m) for m in self.model.get("container.mounts", []) or []]
                mounts.append({"host": f"${{{key}}}", "container": target.text().strip(), "read_only": False})
                values["container.mounts"] = mounts
            self.model.set_many(values)

        dlg = FormDialog(self, "Add folder", "Add", accept, validate)
        dlg.add_field("Inside", parent)
        dlg.add_field("Name", name)
        dlg.add(mount)
        dlg.add(target)
        name.textEdited.connect(name_changed)
        target.textEdited.connect(lambda _t: (edited.__setitem__("target", True), dlg.revalidate()))
        mount.toggled.connect(lambda on: (target.setEnabled(bool(on)), dlg.revalidate()))
        parent.currentIndexChanged.connect(lambda _i: dlg.revalidate())
        dlg.open()
        name.setFocus()

    def _rename_folder(self, node: cfg.FolderNode) -> None:
        layout = self._layout()
        nodes = cfg.folder_tree(layout)
        name = line_edit(node.name)

        def validate() -> str | None:
            n = name.text().strip()
            if not NAME_RE.match(n or "-/"):
                return "Use letters, numbers, ., - or _"
            if n != node.name and any(x.parent == node.parent and x.name == n for x in nodes):
                return f"{n} already exists there"
            return None

        def accept() -> None:
            new_layout = dict(layout)
            new_layout[node.key] = f"${{{node.parent}}}/{name.text().strip()}"
            self.model.set("layout", new_layout)

        dlg = FormDialog(self, "Rename folder", "Rename", accept, validate)
        dlg.add_field("Name", name)
        name.textEdited.connect(lambda _t: dlg.revalidate())
        dlg.open()

    def _remove_folder(self, node: cfg.FolderNode) -> None:
        layout = self._layout()
        keys = cfg.descendants(layout, node.key)
        names = ", ".join(folder_paths(layout)[k] for k in keys)
        message = (f"{names} will no longer be created or available in the container. "
                   "Folders that already exist on disk are kept.")

        def remove() -> None:
            new_layout = {k: v for k, v in layout.items() if k not in keys}
            refs = {f"${{{k}}}" for k in keys}
            mounts = [dict(m) for m in self.model.get("container.mounts", []) or [] if m.get("host") not in refs]
            self.model.set_many({"layout": new_layout, "container.mounts": mounts})

        confirm(self, f"Remove {node.name}?", message, "Remove", remove)

    # ---------------------------------------------------------------- repositories
    def _build_repos(self) -> None:
        self.repo_card.clear()
        m = self.model
        w.clear_layout(self.clone_notice)
        found = {rid: f for rid, f in m.found_clones.items() if m.resolved.repo(rid) and m.resolved.repo(rid).enabled}
        if found:
            n = len(found)
            bar = w.info_bar(w.SEV_INFO, f"{n} already cloned", "Used as they are, nothing is cloned again.")
            bar.setToolTip(f"Found in {m.paths.short(m.resolved.code_dir)}"
                           + (". Folder names were updated to match." if m.adopted else ""))
            self.clone_notice.addWidget(bar)
        for repo in m.resolved.repos:
            toggle = fluentqt.ToggleSwitch(isOn=repo.enabled, onContent="", offContent="")
            toggle.toggled.connect(lambda on, r=repo.id: self._set_repo(r, {"enabled": bool(on)}))
            name = w.label(repo.id)
            changed = next((d for d in m.drift if d.repo == repo.id), None) if repo.enabled else None
            clone = None if changed is not None else m.found_clones.get(repo.id)
            lines = [f"Folder: {repo.folder}", f"URL: {repo.url}",
                     f"tfc enter {repo.id} opens: {'the repository' if repo.workspace == '.' else repo.workspace}"]
            if repo.id in ("core", "io"):
                lines.append("Separate copy: vehicle and simulation also contain it as a submodule.")
            if clone and repo.enabled:
                lines.append(f"Already cloned in {m.paths.short(clone.clone.path)}")
            text = w.hbox(name, "stretch", spacing=8)
            if clone and repo.enabled:
                branch = w.button(clone.clone.branch or "detached", "repo")
                branch.setEnabled(False)
                branch.setToolTip("Already cloned on this branch. tfc-devenman does not switch branches of existing "
                                  "clones; use git in the repository.")
                status = w.StatusIcon("done", 16)
                status.setToolTip(f"Already cloned in {m.paths.short(clone.clone.path)}. Used as it is.")
            else:
                branch = w.button(repo.branch_for(m.resolved.platform), "repo",
                                  on_click=lambda r=repo: self._pick_branch(r))
                branch.setToolTip("Choose the branch to clone")
                branch.setEnabled(repo.enabled)
                status = None
            edit = w.icon_button("edit", f"Edit {repo.id}", lambda r=repo: self._repo_dialog(r))
            err = w.InlineError(56)
            issues = [i.message for i in m.issues_under(f"repos.{repo.id}")]
            conflict = m.clone_conflicts.get(repo.id)
            if conflict and repo.enabled and not issues:
                issues = [f"{repo.folder} already holds another repository ({conflict.clone.remote or 'no remote'})."
                          " Choose another folder in Edit."]
            err.set_text(issues[0] if issues else None)
            note = w.InlineError(56, status="warning")
            if changed is not None and not issues:
                status = w.StatusIcon("warning", 16)
                status.setToolTip("Changed outside the app")
                sentence = changed.text[0].upper() + changed.text[1:] + "."
                note.set_text(sentence + (" Review & apply clones it again." if "removed" in changed.text else ""))
            top = w.hbox(toggle, 8, w.Icon("repo", 20), spacing=8)
            top.addLayout(text, 1)
            if status is not None:
                top.addWidget(status)
            top.addWidget(branch)
            top.addWidget(edit)
            row = w.HoverRow("\n".join(lines))
            row.setLayout(w.vbox(top, err, note, spacing=2, margins=(16, 8, 12, 8)))
            self.repo_card.add_row(row)

    def _set_repo(self, repo_id: str, fields: dict) -> None:
        repo = self.model.resolved.repo(repo_id)
        if repo is None:
            return
        if repo.extra:
            extras = [dict(e) for e in (self.model.get("repos.extra", []) or [])]
            for e in extras:
                if e.get("id") == repo_id:
                    e.update(fields)
            self.model.set("repos.extra", extras)
        else:
            self.model.set_many({f"repos.{repo_id}.{k}": v for k, v in fields.items()})

    def _pick_branch(self, repo) -> None:
        current = repo.branch_for(self.model.resolved.platform)
        pick_branch(self, self.model, repo.url, current, lambda b, r=repo.id: self._set_repo(r, {"branch": b}))

    def _repo_dialog(self, repo) -> None:
        adding = repo is None
        m = self.model
        rid = line_edit("" if adding else repo.id, placeholder="lanes")
        url = line_edit("" if adding else repo.url, placeholder="git@github.com:TecnicoFuelCell/<repo>.git")
        branch_value = {"name": "main" if adding else repo.branch_for(m.resolved.platform)}
        branch = w.button(branch_value["name"], "repo")
        folder = line_edit("" if adding else repo.folder)
        ws_value = {"path": "." if adding else repo.workspace}
        workspace = w.button("", "folder")
        submodules = fluentqt.CheckBox("Clone submodules")
        submodules.setChecked(False if adding else repo.submodules)
        folder_touched = {"v": not adding}

        def show_workspace() -> None:
            p = ws_value["path"]
            workspace.setText("Repository root (.)" if p == "." else p)

        def set_workspace(p: str) -> None:
            ws_value["path"] = p
            show_workspace()
            dlg.revalidate()

        def set_branch(b: str) -> None:
            branch_value["name"] = b
            branch.setText(b)
            dlg.revalidate()

        def open_workspaces() -> None:
            local = None
            if not adding and folder.text().strip() == repo.folder:
                local = m.resolved.repo_path(repo)
            pick_workspace(self, m, url.text().strip(), branch_value["name"], ws_value["path"], set_workspace, local)

        show_workspace()
        branch.clicked.connect(lambda *_: pick_branch(self, m, url.text().strip(), branch_value["name"], set_branch))
        workspace.clicked.connect(lambda *_: open_workspaces())

        def url_changed(text: str) -> None:
            if not folder_touched["v"]:
                base = text.strip().rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]
                folder.setText(base[:-4] if base.endswith(".git") else base)
            dlg.revalidate()

        def validate() -> str | None:
            if adding:
                i = rid.text().strip()
                if not REPO_ID_RE.match(i):
                    return "Name: lowercase letters, numbers, - or _ (used in tfc enter <name>)"
                if m.resolved.repo(i) is not None:
                    return f"{i} already exists"
            if not url.text().strip():
                return "Enter the SSH clone URL"
            if not NAME_RE.match(folder.text().strip() or "-/"):
                return "Folder: letters, numbers, ., - or _"
            tree = m.tree_cache.get((url.text().strip(), branch_value["name"]))
            p = ws_value["path"]
            if tree is not None and p != "." and p not in tree.dirs:
                return f"{p} does not exist in {branch_value['name']}. Choose the ROS workspace again."
            return None

        def accept() -> None:
            fields = {"url": url.text().strip(), "branch": branch_value["name"], "folder": folder.text().strip(),
                      "workspace": posixpath.normpath(ws_value["path"] or "."),
                      "submodules": submodules.isChecked()}
            if adding:
                extras = [dict(e) for e in (m.get("repos.extra", []) or [])]
                extras.append({"id": rid.text().strip(), "enabled": True, **fields})
                m.set("repos.extra", extras)
            else:
                if isinstance(repo.branch, dict) and fields["branch"] == repo.branch_for(m.resolved.platform):
                    fields.pop("branch")
                changed = {k: v for k, v in fields.items() if getattr(repo, k) != v}
                if changed:
                    self._set_repo(repo.id, changed)

        title = "Add repository" if adding else f"Edit {repo.id}"
        dlg = FormDialog(self, title, "Add" if adding else "Save", accept, validate, width=680)
        url.setToolTip(url.text())
        url.textChanged.connect(url.setToolTip)
        if adding:
            dlg.add_field("Name", rid, "Short name used in tfc enter <name>")
        dlg.add_field("SSH clone URL", url)
        dlg.add_field("Branch", branch, "Opens a search of the repository's branches", stretch=False)
        dlg.add_field("Folder", folder, "Folder name inside your repositories folder")
        dlg.add_field("ROS workspace", workspace,
                      "Where tfc enter opens: a folder from the selected branch, or the repository itself",
                      stretch=False)
        dlg.add(submodules)
        if not adding and repo.extra:
            dlg.add(w.button("Remove this repository", "delete", w.SUBTLE, on_click=lambda: (
                dlg.dialog.close(),
                m.set("repos.extra", [e for e in (m.get("repos.extra", []) or []) if e.get("id") != repo.id]))))
        for e in (rid, url, folder):
            e.textEdited.connect(lambda _t: dlg.revalidate())
        url.textEdited.connect(url_changed)
        folder.textEdited.connect(lambda _t: folder_touched.__setitem__("v", True))
        dlg.open()

    # ---------------------------------------------------------------- refresh
    def refresh(self) -> None:
        m = self.model
        folder_sig = (repr(m.get("layout")), repr(m.get("container.mounts")), str(m.resolved.layout.get("root")))
        if folder_sig != self._folder_sig:
            self._folder_sig = folder_sig
            self._build_folders()
        layout_issues = [i.message for i in m.issues_under("layout")]
        self.folder_error.set_text(layout_issues[0] if layout_issues else None)
        repo_sig = repr([(r.id, r.enabled, r.branch, r.folder, r.workspace, r.url) for r in m.resolved.repos]) + \
            repr([i.message for i in m.issues_under("repos")]) + \
            repr({k: (str(v.clone.path), v.clone.branch) for k, v in m.found_clones.items()}) + \
            repr(sorted(m.clone_conflicts)) + repr([(d.repo, d.text) for d in m.drift if d.repo])
        if repo_sig != self._repo_sig:
            self._repo_sig = repo_sig
            self._build_repos()


# --------------------------------------------------------------------------
# Docker: platform, container, mounts
# --------------------------------------------------------------------------

PLATFORM_CHOICES = [("auto", "Automatic"), ("x86", "x86 (x86_64)"), ("arm", "arm (arm64)")]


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
        self.platform_row = w.SettingRow("desktop", "Architecture", self.platform,
                                         tooltip="Selects Dockerfile.x86 or Dockerfile.arm and the image tag")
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
        self._mount_sig = None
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
        used = {m.get("host") for m in mounts}
        layout = self.model.get("layout", {}) or {}
        free = next((k for k in folder_paths(layout) if f"${{{k}}}" not in used and k != "root"), "data")
        name = folder_paths(layout).get(free, free).rsplit("/", 1)[-1] or free
        mounts.append({"host": f"${{{free}}}", "container": f"/data/{name}", "read_only": False})
        self.model.set("container.mounts", mounts)

    def _remove_mount(self, index: int) -> None:
        mounts = self._mounts()
        if index < len(mounts):
            mounts.pop(index)
            self.model.set("container.mounts", mounts)

    def _browse_host(self, index: int) -> None:
        start = str(self.model.resolved.layout.get("root", self.model.paths.home))
        path = QFileDialog.getExistingDirectory(self, "Choose a folder on this computer", start)
        if path:
            self._set_mount(index, "host", self.model.paths.short(path))

    def _host_combo(self, index: int, value: str) -> fluentqt.ComboBox:
        combo = fluentqt.ComboBox()
        combo.setMinimumWidth(180)
        layout = self.model.get("layout", {}) or {}
        rel = folder_paths(layout)
        for node in cfg.folder_tree(layout):
            combo.addItem(rel[node.key] or "Root folder", f"${{{node.key}}}")
        if combo.findData(value) < 0:
            combo.addItem(f"Other: {value}", value)
        combo.setCurrentIndex(combo.findData(value))
        combo.setToolTip("Folder on this computer")
        combo.currentIndexChanged.connect(
            lambda i, k=index, c=combo: self._set_mount(k, "host", c.itemData(i)) if i >= 0 else None)
        return combo

    def _build_mounts(self) -> None:
        self.mount_card.clear()
        self.targets: list = []
        issues = self.model.issues_under("container.mounts")
        for i, m in enumerate(self._mounts()):
            host = self._host_combo(i, str(m.get("host", "")))
            browse = w.icon_button("browse", "Choose another folder", lambda k=i: self._browse_host(k))
            target = line_edit(str(m.get("container", "")))
            target.setFont(w.theme.mono_font(13))
            target.setToolTip("Path inside the container")
            target.textEdited.connect(lambda t, k=i: self._set_mount(k, "container", t))
            ro = fluentqt.CheckBox("Read-only")
            ro.setChecked(bool(m.get("read_only", False)))
            ro.toggled.connect(lambda on, k=i: self._set_mount(k, "read_only", bool(on)))
            delete = w.icon_button("delete", "Remove from the container", lambda k=i: self._remove_mount(k))
            err = w.InlineError(34)
            msgs = [iss.message for iss in issues if iss.path.startswith(f"container.mounts[{i}]")]
            err.set_text(msgs[0] if msgs else None)
            row = w.widget_of(w.vbox(
                w.hbox(w.Icon("folder", 20), host, browse, w.Icon("arrow_right", 16, "textSecondary"), target, ro,
                       delete, spacing=8),
                err, spacing=2, margins=(16, 8, 12, 8)))
            self.targets.append((target, err))
            self.mount_card.add_row(row)

    def refresh(self) -> None:
        m = self.model
        current = cfg.LEGACY_PLATFORMS.get(m.get("platform", "auto"), m.get("platform", "auto"))
        idx = next((i for i, (k, _) in enumerate(PLATFORM_CHOICES) if k == current), 0)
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
        focused = any(t.hasFocus() for t, _ in getattr(self, "targets", []))
        sig = (repr([(x.get("host"), x.get("read_only")) for x in mounts]), len(mounts), repr(m.get("layout")))
        if sig != self._mount_sig or not hasattr(self, "targets"):
            self._mount_sig = sig
            self._build_mounts()
        elif not focused:
            for (target, _), mount in zip(self.targets, mounts):
                sync_text(target, str(mount.get("container", "")))
        issues = m.issues_under("container.mounts")
        for i, (_, err) in enumerate(getattr(self, "targets", [])):
            msgs = [iss.message for iss in issues if iss.path.startswith(f"container.mounts[{i}]")]
            err.set_text(msgs[0] if msgs else None)
        w.clear_layout(self.mount_chip_holder)
        errors = [iss for iss in issues if iss.path.startswith("container.mounts[")]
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
        self.launcher_name = line_edit(width=220)
        self.launcher_name.textEdited.connect(lambda t: model.set("desktop.name", t))
        self.launcher_name_row = w.SettingRow("edit", "Launcher name", self.launcher_name,
                                              tooltip="The name shown in the app menu and on the desktop")
        L.addWidget(self.launcher_name_row)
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
        sync_text(self.launcher_name, m.get("desktop.name", "") or "")
        self.launcher_name.setPlaceholderText(f"TFC {m.resolved.container_name}")
        self.launcher_name_row.set_error(m.issue_at("desktop.name"))
        self.launcher_name_row.setEnabled(desk)
