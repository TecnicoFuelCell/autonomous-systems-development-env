"""Management area after setup: Dashboard, Workspace, Docker, Shortcuts, Activity, Settings."""

from __future__ import annotations

import json
import socket

import fluentqt
from fluentqt import FontRole
from PySide6.QtCore import QCoreApplication, QUrl, Qt, Signal
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from tfc_devenman import __version__, activity, compose, config as cfg
from tfc_devenman import drift as drift_mod
from tfc_devenman.gui import installer, theme, widgets as w
from tfc_devenman.gui.model import SetupModel
from tfc_devenman.gui.pages.forms import DockerForm, ListCard, ShortcutsForm, WorkspaceForm
from tfc_devenman.gui.pages.review import ReviewApplyView
from tfc_devenman.gui.terminal import open_terminal
from tfc_devenman.gui.updater import UpdateRow
from tfc_devenman.gui.watcher import EnvironmentWatcher
from tfc_devenman.gui.workers import run_async
from tfc_devenman.modules import docker as docker_mod
from tfc_devenman.plan import ApplyBusy, Op
from tfc_devenman.runlock import LockBusy, RunLock
from tfc_devenman.runner import SystemRunner

NAV = [
    ("dashboard", "dashboard", "Dashboard", None),
    ("workspace", "workspace", "Workspace", ("layout", "repos")),
    ("docker", "docker", "Docker", ("container", "image", "platform")),
    ("shortcuts", "shortcuts", "Shortcuts", ("shell", "desktop")),
    ("activity", "activity", "Activity", None),
]
NAV_FOOTER = [("settings", "settings", "Settings", None)]
NAV_GROUPS = {"workspace": "Workspace", "docker": "Docker", "shortcuts": "Shortcuts"}  # plan group per page


# --------------------------------------------------------------------------
# Navigation list (same rail as the wizard stepper, after setup)
# --------------------------------------------------------------------------

class NavItem(QWidget):
    clicked = Signal(str)

    def __init__(self, key: str, icon: str, text: str, parent=None):
        super().__init__(parent)
        self.key = key
        self.selected = False
        self.hover = False
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(text)
        self.badges = w.hbox(spacing=0)
        self.setLayout(w.hbox(w.Icon(icon, 20), 8, w.label(text), "stretch", self.badges,
                              spacing=4, margins=(12, 8, 12, 8)))
        theme.bus().changed.connect(self.update)

    def set_selected(self, on: bool) -> None:
        self.selected = on
        self.update()

    def set_badges(self, errors: int, changed: int = 0) -> None:
        """Errors in the settings; things on the computer that changed outside the app."""
        w.clear_layout(self.badges)
        if errors:
            self.badges.addWidget(w.CountChip("failed", errors))
        if changed:
            chip = w.CountChip("warning", changed)
            chip.setToolTip(f"{changed} change{'s' if changed != 1 else ''} made outside the app")
            self.badges.addWidget(chip)

    def enterEvent(self, e):
        self.hover = True
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.update()

    def mousePressEvent(self, e):
        self.clicked.emit(self.key)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self.key)
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter
        c = theme.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.selected or self.hover:
            p.setPen(Qt.NoPen)
            p.setBrush(c["subtleSecondary"] if self.selected else c["subtleTertiary"])
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0, 1, 0, -1), 4, 4)
        if self.selected:
            p.setBrush(c["accentDefault"])
            h = self.height() * 0.45
            p.drawRoundedRect(QRectF(0, (self.height() - h) / 2, 3, h), 1.5, 1.5)
        if self.hasFocus():
            p.setPen(c["strokeFocusOuter"])
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 4, 4)


class NavList(QWidget):
    selected = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(232)
        self.items: dict[str, NavItem] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 16, 12, 16)
        lay.setSpacing(2)
        for key, icon, text, _ in NAV:
            lay.addWidget(self._add(key, icon, text))
        lay.addStretch(1)
        for key, icon, text, _ in NAV_FOOTER:
            lay.addWidget(self._add(key, icon, text))

    def _add(self, key, icon, text) -> NavItem:
        item = NavItem(key, icon, text)
        item.clicked.connect(self.select)
        self.items[key] = item
        return item

    def select(self, key: str) -> None:
        for k, item in self.items.items():
            item.set_selected(k == key)
        self.selected.emit(key)


# --------------------------------------------------------------------------
# Dashboard
# --------------------------------------------------------------------------

class Dashboard(w.Page):
    rebuild_requested = Signal()
    open_activity = Signal()
    open_settings = Signal()
    apply_requested = Signal()

    def __init__(self, model: SetupModel, parent=None):
        super().__init__("Dashboard", parent)
        self.model = model
        self._state: str | None = None
        self._busy = False
        self._install_result: tuple | None = None
        self._container_op: str | None = None  # "Stopping…" / "Starting…" while our compose command runs
        self._repos: list | None = None  # last probe: (repo id, branch or None, uncommitted changes)
        self.notice = QVBoxLayout()
        self.add(self.notice)
        self.banner = QVBoxLayout()
        self.add(self.banner)

        card = fluentqt.Card()
        self.status_icon = w.StatusIcon("waiting", 20)
        self.status_text = w.label("Checking…", FontRole.Body, w.SECONDARY)
        self.name = w.label("", FontRole.BodyStrong)
        self.image = w.label("", FontRole.Caption, w.SECONDARY)
        self.start_stop = w.button("Start", "start", on_click=self._start_stop)
        # Enter: the main part opens the default repository, the arrow lists all of them.
        self.enter = fluentqt.SplitButton("Enter")
        self.enter.setFluentStyle(w.ACCENT)
        self.enter.setIconGlyph(w.glyph("enter"), 16)
        self.enter.setFluentLayout(fluentqt.Button.ButtonLayout.IconBefore)
        self.enter.clicked.connect(lambda *_: self._enter(None))
        self.enter_menu = fluentqt.FluentMenu("", self.enter)  # FluentQt 1.13: the overloads without a title raise
        self.enter.setMenu(self.enter_menu)
        self.create = w.button("Create container", "add", w.ACCENT, on_click=self.apply_requested.emit)
        self.rebuild = w.button("Rebuild image", "retry", w.SUBTLE, on_click=self.rebuild_requested.emit)
        card.setLayout(w.vbox(
            w.hbox(w.Icon("docker", 24), 4, w.vbox(self.name, self.image, spacing=0), "stretch",
                   self.status_icon, self.status_text, spacing=8),
            w.hbox(self.create, self.enter, self.start_stop, "stretch", self.rebuild, spacing=8),
            spacing=14, margins=(16, 14, 16, 14)))
        self.add(card)
        self._set_actions(None)

        self.add(w.section_header("Repositories"))
        self.repo_card = ListCard()
        self.add(self.repo_card)
        self.add(w.section_header("Recent activity",
                                  w.button("All activity", "activity", w.SUBTLE, on_click=self.open_activity.emit)))
        self.activity_card = ListCard()
        self.add(self.activity_card)
        self.finish()
        self.container_status: str | None = None
        self._sticky: tuple | None = None

    def refresh(self, quiet: bool = False) -> None:
        """quiet: update in place (changes noticed in the background), without showing 'Checking…'."""
        m = self.model
        r = m.resolved
        self.name.setText(r.container_name)
        self.image.setText(r.image)
        self.enter_menu.clear()
        default = r.effective.get("container", {}).get("default_enter")
        for repo in r.enabled_repos:
            action = QAction(f"{repo.id} (default)" if repo.id == default else repo.id, self.enter_menu)
            action.triggered.connect(lambda _=False, rid=repo.id: self._enter(rid))
            self.enter_menu.addAction(action)
        self.enter.setToolTip(f"Open a terminal in {default}" if default else "Open a terminal in the container")
        ctx = m.context()
        self._show_notice()
        if not quiet:
            self._set_actions(None)
            self.status_icon.set_status("running")
            self.status_text.setText("Checking…")

        def probe():
            status = docker_mod.container_status(ctx)
            info = {"status": status, "ours": status is not None and docker_mod.created_by_app(ctx),
                    "image": docker_mod.image_exists(ctx)}
            repos = []
            for repo in r.enabled_repos:
                path = r.repo_path(repo)
                if not (path / ".git").exists():
                    repos.append((repo.id, None, False))
                    continue
                res = ctx.runner.run(["git", "-C", str(path), "rev-parse", "--abbrev-ref", "HEAD"], timeout=10)
                dirty = ctx.runner.run(["git", "-C", str(path), "status", "--porcelain"], timeout=10)
                repos.append((repo.id, res.stdout.strip() if res.ok else "?", bool(dirty.ok and dirty.stdout.strip())))
            return info, repos

        run_async(probe, self._show)
        w.clear_layout(self.activity_card.rows)
        runs = activity.list_runs(m.paths, limit=3)
        if not runs:
            self.activity_card.add_row(w.widget_of(w.hbox(w.label("No activity yet", FontRole.Body, w.TERTIARY),
                                                          margins=(16, 10, 16, 10))))
        for run in runs:
            self.activity_card.add_row(activity_row(run))

    def set_busy(self, busy: bool) -> None:
        """While an apply runs, actions that change the image or container wait."""
        self._busy = busy
        self._set_actions(self._state)
        self._show_notice()

    def _show_notice(self) -> None:
        w.clear_layout(self.notice)
        m = self.model
        if m.applying:
            return
        owner = RunLock(m.paths).held_elsewhere()
        if owner:
            err = ApplyBusy(owner).error
            self.notice.addWidget(w.info_bar(w.SEV_INFO, err.title, err.fix))
        elif m.recovery is not None:
            during = f" during {m.recovery.op_title}" if m.recovery.op_title else ""
            action = w.button("Review & apply", style=w.ACCENT, on_click=self.apply_requested.emit)
            self.notice.addWidget(w.info_bar(w.SEV_WARNING, f"Last apply stopped{during}",
                                             "Nothing was left half-done.", action))
        elif m.drift:
            self.notice.addWidget(drift_bar(m.drift, w.button("Review & apply", style=w.ACCENT,
                                                              on_click=self.apply_requested.emit)))
        elif self._install_result is not None:
            self.notice.addWidget(w.info_bar(*self._install_result))
        else:
            bar = installer.offer_bar(m, self._installed)
            if bar is not None:
                self.notice.addWidget(bar)
            elif m.update_release is not None:
                view = w.button("View", on_click=self.open_settings.emit)
                self.notice.addWidget(w.info_bar(w.SEV_INFO, f"Version {m.update_release.version} is available",
                                                 "Download and install it from Settings.", view))

    def _installed(self, notice) -> None:
        self._install_result = notice
        self._show_notice()

    def _set_actions(self, state: str | None) -> None:
        """state: None (checking), missing, foreign, running, stopped."""
        self._state = state
        ours = state in ("running", "stopped")
        self.create.setVisible(state == "missing")
        self.create.setEnabled(not self._busy)
        for b in (self.enter, self.start_stop):
            b.setVisible(state not in ("missing", "foreign"))
            b.setEnabled(ours)
        self.start_stop.setEnabled(ours and not self._busy and self._container_op is None)
        self.rebuild.setEnabled(state is not None and not self._busy)
        if state == "running":
            self.start_stop.setText("Stop")
            self.start_stop.setIconGlyph(w.glyph("stop"), 16)
        else:
            self.start_stop.setText("Start")
            self.start_stop.setIconGlyph(w.glyph("start"), 16)

    def _show(self, result) -> None:
        info, repos = result
        status = info["status"]
        self.container_status = status
        self.rebuild.setText("Rebuild image" if info["image"] else "Build image")
        self._message(self._sticky)
        if status is None:
            state = "missing"
            self.status_icon.set_status("waiting")
            self.status_text.setText("Not created")
        elif not info["ours"]:
            state = "foreign"
            self.status_icon.set_status("warning")
            self.status_text.setText(f"{status.capitalize()} · not created by tfc-devenman")
            action = w.button("Review & apply", style=w.ACCENT, on_click=self.apply_requested.emit)
            self._message((w.SEV_WARNING, "Not created by tfc-devenman", "Apply your settings to replace it.", action))
        elif status == "running":
            state = "running"
            self.status_icon.set_status("done")
            self.status_text.setText("Running")
        else:
            state = "stopped"
            self.status_icon.set_status("waiting")
            self.status_text.setText(status.capitalize())
        if self._container_op is not None:  # our own start/stop is still running
            self.status_icon.set_status("running")
            self.status_text.setText(self._container_op)
        self._set_actions(state)
        self._repos = repos
        self._render_repos()

    def _render_repos(self) -> None:
        w.clear_layout(self.repo_card.rows)
        removed = {d.repo for d in self.model.drift if d.repo and "removed" in d.text}
        for rid, branch, dirty in self._repos:
            gone = branch is None and rid in removed
            caption = "removed outside the app" if gone else "not cloned" if branch is None else branch
            row = w.ElidedRow("warning" if gone else "done" if branch else "waiting", rid)
            row.layout().setContentsMargins(16, 8, 16, 8)
            row.trailing.addWidget(w.label(caption, FontRole.Caption, w.SECONDARY))
            if dirty:
                row.trailing.addWidget(w.label("· uncommitted changes", FontRole.Caption, w.SECONDARY))
            self.repo_card.add_row(row)

    def show_drift(self) -> None:
        self._show_notice()
        if self._repos is not None:
            self._render_repos()

    def _message(self, spec: tuple | None) -> None:
        w.clear_layout(self.banner)
        if spec:
            self.banner.addWidget(w.info_bar(*spec))

    def _start_stop(self) -> None:
        m = self.model
        ctx = m.context()
        if not m.paths.compose_override.exists():
            self._message((w.SEV_ERROR, "Container settings not written yet", "Apply your settings first."))
            return
        args = ("stop",) if self.container_status == "running" else ("up", "-d", "--no-build")
        self._container_op = "Stopping…" if args[0] == "stop" else "Starting…"
        self.start_stop.setEnabled(False)
        self.status_icon.set_status("running")
        self.status_text.setText(self._container_op)

        def work():
            lock = RunLock(ctx.paths)
            try:
                lock.acquire(f"tfc-devenman container {args[0]}")
            except LockBusy as busy:
                return None, [busy.owner]
            try:
                lines: list[str] = []
                code = ctx.runner.stream(compose.compose_cmd(ctx.resolved, ctx.paths, *args), lines.append)
                return code, lines
            finally:
                lock.release()

        def done(result):
            code, lines = result
            self._container_op = None
            self.start_stop.setEnabled(True)
            if code is None:
                err = ApplyBusy(lines[0]).error
                self._sticky = (w.SEV_WARNING, err.title, err.fix)
            elif code != 0:
                err = m.errors_catalog.describe(f"docker compose {args[0]}", "\n".join(lines))
                self._sticky = (w.SEV_ERROR, err.title, err.fix)
            else:
                self._sticky = None
            self.refresh()

        run_async(work, done)

    def _enter(self, target: str | None) -> None:
        cmd = self.model.tfc_command + ["enter"] + ([target] if target else [])
        problem = open_terminal(cmd, self.model.get("desktop.terminal", "auto"))
        if problem:
            self._message((w.SEV_INFO, "Open a terminal", problem))


def drift_bar(items: list, action: QWidget) -> QWidget:
    """Changes made outside the app; one per line when there are several, so none is cut off."""
    n = len(items)
    title = "Changed outside the app" if n == 1 else f"{n} changes outside the app"
    short = n == 1 and len(items[0].text) <= 60
    bar = w.info_bar(w.SEV_WARNING, title, drift_mod.summary(items), action, single_line=short)
    bar.setToolTip(drift_mod.full_list(items))
    return bar


def run_title(run: activity.Run) -> str:
    if run.status == "interrupted":
        return "Apply interrupted"
    if run.status == "running":
        return "Applying changes"
    return "Applied changes" if run.kind == "apply" else run.kind.capitalize()


def activity_row(run: activity.Run) -> QWidget:
    counts = ", ".join(f"{v} {k}" for k, v in run.counts.items())
    row = w.ElidedRow(run.status, run_title(run), counts)
    row.layout().setContentsMargins(16, 8, 16, 8)
    row.trailing.addWidget(w.label(run.started.strftime("%d %b %H:%M"), FontRole.Caption, w.SECONDARY))
    return row


# --------------------------------------------------------------------------
# Activity
# --------------------------------------------------------------------------

GROUP_ICONS = {"Settings": "settings", "Workspace": "workspace", "Docker": "docker", "Shortcuts": "shortcuts"}


class ActivityPage(QWidget):
    """Runs -> steps of one run (status, reason, duration) -> output of one step."""

    def __init__(self, model: SetupModel, parent=None):
        super().__init__(parent)
        self.model = model
        self.stack = QStackedWidget()
        self.list_page = w.Page("Activity")
        self.list_card = ListCard()
        self.list_page.add(self.list_card)
        self.list_page.finish()

        self.steps_page = w.Page("")
        self.steps_title = w.label("", FontRole.Subtitle)
        self.steps_status = w.StatusIcon("done", 20)
        self.steps_chips = w.hbox(spacing=12)
        self.steps_page.add(w.hbox(w.icon_button("back", "Back to Activity", lambda: self.stack.setCurrentWidget(
            self.list_page)), self.steps_status, self.steps_title, "stretch", self.steps_chips, spacing=8))
        self.steps_banner = QVBoxLayout()
        self.steps_page.add(self.steps_banner)
        self.steps_box = QVBoxLayout()
        self.steps_box.setSpacing(12)
        self.steps_page.add(self.steps_box)
        self.steps_page.finish()

        self.output_page = QWidget()
        self.output_title = w.label("", FontRole.Subtitle)
        self.output_log = w.LogView()
        log_card = fluentqt.Card()
        log_card.setLayout(w.vbox(self.output_log, margins=(1, 1, 1, 1)))
        self.output_page.setLayout(w.vbox(
            w.hbox(w.icon_button("back", "Back to the steps", lambda: self.stack.setCurrentWidget(self.steps_page)),
                   self.output_title, "stretch", spacing=8),
            log_card, spacing=12, margins=(32, 20, 32, 20)))
        for page in (self.list_page, self.steps_page, self.output_page):
            self.stack.addWidget(page)
        QVBoxLayout(self).addWidget(self.stack)
        self.layout().setContentsMargins(0, 0, 0, 0)

    def _open(self, run: activity.Run) -> None:
        self.steps_title.setText(f"{run_title(run)} · {run.started:%d %b %Y %H:%M}")
        self.steps_status.set_status(run.status)
        w.clear_layout(self.steps_chips)
        for status in ("done", "warning", "failed", "blocked", "waiting"):
            if run.counts.get(status):
                self.steps_chips.addWidget(w.CountChip(status, run.counts[status]))
        w.clear_layout(self.steps_banner)
        failed = next((t for t in run.tasks if t["status"] == "failed"), None)
        if failed and failed.get("error"):
            self.steps_banner.addWidget(w.info_bar(w.SEV_ERROR, failed["error"]["title"], failed["error"]["fix"]))
        w.clear_layout(self.steps_box)
        for group in GROUP_ICONS:
            tasks = [t for t in run.tasks if t["group"] == group]
            if not tasks:
                continue
            card = w.GroupCard(GROUP_ICONS[group], group)
            counts: dict[str, int] = {}
            for t in tasks:
                counts[t["status"]] = counts.get(t["status"], 0) + 1
                row = w.ElidedRow(t["status"], t["title"], t.get("detail", ""))
                if t.get("error"):
                    row.set_caption(t["error"]["title"])
                elif t.get("warning"):
                    row.set_caption(t["warning"])
                elif t["status"] == "blocked":
                    row.set_caption("Blocked")
                if t.get("output"):
                    show = lambda task=t: self._show_output(task)  # noqa: E731
                    row.trailing.addWidget(w.button("Show output", "output", w.SUBTLE, on_click=show)
                                           if t["status"] == "failed" else w.icon_button("output", "Show output", show))
                if t["status"] in ("done", "warning", "failed"):
                    m, s = divmod(int(t.get("duration", 0)), 60)
                    row.trailing.addWidget(w.label(f"{m}:{s:02d}", FontRole.Caption, w.SECONDARY))
                card.rows.addWidget(row)
            card.set_counts(counts)
            card.set_expanded(bool(counts.get("failed") or counts.get("warning")) or len(run.tasks) <= 4)
            self.steps_box.addWidget(card)
        self.stack.setCurrentWidget(self.steps_page)

    def _show_output(self, task: dict) -> None:
        self.output_title.setText(f"Output · {task['title']}")
        self.output_log.set_lines(task.get("output", []))
        self.stack.setCurrentWidget(self.output_page)

    def refresh(self) -> None:
        self.stack.setCurrentWidget(self.list_page)
        self.list_card.clear()
        runs = activity.list_runs(self.model.paths)
        if not runs:
            self.list_card.add_row(w.widget_of(w.hbox(w.label("No activity yet", FontRole.Body, w.TERTIARY),
                                                      margins=(16, 10, 16, 10))))
        for run in runs:
            row = activity_row(run)
            row.setCursor(Qt.PointingHandCursor)
            row.mousePressEvent = lambda e, r=run: self._open(r)
            self.list_card.add_row(row)

# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------

THEMES = [("system", "Use system setting"), ("light", "Light"), ("dark", "Dark")]


class SettingsPage(w.Page):
    rerun_setup = Signal()
    imported = Signal()

    def __init__(self, model: SetupModel, parent=None):
        super().__init__("Settings", parent)
        self.model = model
        self.banner = QVBoxLayout()
        self.add(self.banner)
        self.add(w.section_header("Appearance"))
        self.theme_box = fluentqt.ComboBox()
        self.theme_box.setMinimumWidth(200)
        for key, text in THEMES:
            self.theme_box.addItem(text, key)
        self.theme_box.currentIndexChanged.connect(self._theme_changed)
        self.add(w.SettingRow("theme_dark", "Theme", self.theme_box))
        self.size = fluentqt.Slider(Qt.Horizontal)
        self.size.setRange(0, len(theme.TEXT_SCALES) - 1)
        self.size.setPageStep(1)
        self.size.setMinimumWidth(200)
        self.size_label = w.label("", FontRole.Caption, w.SECONDARY)
        self.size.valueChanged.connect(self._size_changed)
        row = w.SettingRow("text_size", "Text size")
        row.add_control(self.size_label)
        row.add_control(self.size)
        self.add(row)

        self.add(w.section_header("Setup"))
        self.wizard_btn = w.button("Open wizard", on_click=self.rerun_setup.emit)
        self.add(w.SettingRow("start", "Run the setup wizard again", self.wizard_btn))
        self.add(w.SettingRow("import", "Import settings", w.button("Import", on_click=self._import)))
        self.add(w.SettingRow("export", "Export settings", w.button("Export", on_click=self._export)))
        self.add(w.SettingRow("reset", "Reset everything to recommended",
                              w.button("Reset", on_click=self._confirm_reset)))
        self.add(w.SettingRow("browse", "Settings folder",
                              w.button("Open folder", "open", on_click=lambda: QDesktopServices.openUrl(
                                  QUrl.fromLocalFile(str(model.paths.config_dir))))))
        self.add(w.section_header("About"))
        self.app_row = w.SettingRow("info", f"tfc-devenman {__version__}")
        self.check_button = w.button("Check for updates", on_click=self._check_update)
        self.app_button = w.button("", on_click=self._install_or_uninstall)
        self.app_row.add_control(self.check_button)
        self.app_row.add_control(self.app_button)
        self.add(self.app_row)
        self.update_row = UpdateRow(model, self._message)
        self.add(self.update_row)
        self.finish()
        self.sync()

    def _check_update(self) -> None:
        self.check_button.setEnabled(False)
        self.check_button.setText("Checking…")

        def done(release, error) -> None:
            self.check_button.setEnabled(True)
            self.check_button.setText("Check for updates")
            if error is not None:
                self._message((w.SEV_WARNING, error.title, error.fix))
            elif release is None:
                self._message((w.SEV_SUCCESS, "You have the latest version", f"tfc-devenman {__version__}"))
            else:
                self._message(None)

        self.model.check_update(force=True, on_done=done)

    def _sync_app_button(self) -> None:
        kind = installer.offer(self.model)
        if kind is not None:
            self.app_button.setText("Install")
        elif installer.installed_here(self.model):
            self.app_button.setText("Uninstall")
        self.app_button.setVisible(kind is not None or installer.installed_here(self.model))

    def _install_or_uninstall(self) -> None:
        def done(notice) -> None:
            self._message(notice)
            self.app_button.setEnabled(True)
            self._sync_app_button()

        if installer.offer(self.model) is not None:
            self.app_button.setEnabled(False)
            installer.run_install(self.model, done)
        else:
            installer.confirm_uninstall(self, self.model, done)

    def set_busy(self, busy: bool) -> None:
        self.wizard_btn.setEnabled(not busy)
        self.wizard_btn.setToolTip("Available when the current apply finishes" if busy else "")

    def sync(self) -> None:
        self._sync_app_button()
        current = self.model.get("ui.theme", "system")
        self.theme_box.blockSignals(True)
        self.theme_box.setCurrentIndex(next((i for i, (k, _) in enumerate(THEMES) if k == current), 0))
        self.theme_box.blockSignals(False)
        scale = self.model.get("ui.text_scale", 1.0)
        idx = next((i for i, (s, _) in enumerate(theme.TEXT_SCALES) if abs(s - scale) < 1e-6), 1)
        self.size.blockSignals(True)
        self.size.setValue(idx)
        self.size.blockSignals(False)
        self.size_label.setText(f"{theme.scale_label(scale)} · {round(scale * 100)}%")

    def _theme_changed(self, index: int) -> None:
        key = self.theme_box.itemData(index)
        self.model.set_ui("theme", key)
        theme.apply(key, self.model.get("ui.text_scale", 1.0))

    def _size_changed(self, index: int) -> None:
        scale = theme.TEXT_SCALES[index][0]
        self.model.set_ui("text_scale", scale)
        theme.apply(self.model.get("ui.theme", "system"), scale)
        self.sync()

    def _message(self, spec: tuple | None) -> None:
        w.clear_layout(self.banner)
        if spec:
            long = len(spec) > 2 and len(spec[2]) > 70  # e.g. why an update check failed
            self.banner.addWidget(w.info_bar(*spec, single_line=not long))

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import settings", str(self.model.paths.home),
                                              "tfc-devenman settings (*.tfc.json *.json)")
        if not path:
            return
        try:
            data = json.loads(open(path, encoding="utf-8").read())
        except (OSError, ValueError) as exc:
            self._message((w.SEV_ERROR, "Could not read the file", str(exc)))
            return
        overrides, issues = cfg.import_config(data)
        if issues:
            self._message((w.SEV_ERROR, "Not imported", issues[0].message))
            return
        overrides["ui"] = self.model.overrides.get("ui", {})
        self.model.replace({k: v for k, v in overrides.items() if v != {}})
        self._message((w.SEV_SUCCESS, "Settings imported", "Review & apply to make the changes."))
        self.imported.emit()

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export settings", str(self.model.paths.home / "my-settings.tfc.json"),
                                              "tfc-devenman settings (*.tfc.json)")
        if not path:
            return
        data = cfg.export_config(self.model.saved, self.model.paths.home, platform=self.model.platform.platform,
                                 hostname=socket.gethostname())
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, indent=2) + "\n")
        self._message((w.SEV_SUCCESS, "Settings exported", path))

    def _confirm_reset(self) -> None:
        dialog = fluentqt.ContentDialog(self.window())
        dialog.setTitle("Reset everything to recommended?")
        dialog.setContent(w.label("Your changes are discarded. Nothing changes on this computer until you apply.",
                                  wrap=True))
        dialog.setPrimaryButtonText("Reset")
        dialog.setCloseButtonText("Cancel")
        dialog.primaryButtonClicked.connect(
            lambda: self.model.replace({"ui": self.model.overrides.get("ui", {})} if self.model.overrides.get("ui") else {}))
        dialog.open()


# --------------------------------------------------------------------------
# Management page
# --------------------------------------------------------------------------

class ManagePage(QWidget):
    rerun_setup = Signal()

    def __init__(self, model: SetupModel, parent=None):
        super().__init__(parent)
        self.model = model
        self.nav = NavList()
        self.stack = QStackedWidget()
        self.pages: dict[str, QWidget] = {}

        self.dashboard = Dashboard(model)
        self.dashboard.rebuild_requested.connect(self._rebuild)
        self.dashboard.open_activity.connect(lambda: self.nav.select("activity"))
        self.dashboard.open_settings.connect(lambda: self.nav.select("settings"))
        self.dashboard.apply_requested.connect(lambda: self._open_review())
        self.pages["dashboard"] = self.dashboard
        for key, title, form_cls in (("workspace", "Workspace", WorkspaceForm), ("docker", "Docker", DockerForm),
                                     ("shortcuts", "Shortcuts", ShortcutsForm)):
            page = w.Page(title)
            form = form_cls(model)
            page.add(form)
            if key == "workspace":
                self.workspace_form = form
            if key == "docker":
                self.docker_rebuild = w.button("Rebuild image", "retry", on_click=self._rebuild)
                page.add(w.SettingRow("retry", "Image " + model.resolved.image, self.docker_rebuild))
            page.finish()
            self.pages[key] = page
        self.activity = ActivityPage(model)
        self.pages["activity"] = self.activity
        self.settings = SettingsPage(model)
        self.settings.rerun_setup.connect(self.rerun_setup.emit)
        self.pages["settings"] = self.settings
        for page in self.pages.values():
            self.stack.addWidget(page)

        # Review & apply for pending changes (and Rebuild image).
        self.review = ReviewApplyView(model)
        self.review.actions_changed.connect(self._update_review_footer)
        self.review_back = w.button("Back", on_click=self._leave_review)
        self.review_primary = w.button("Apply", style=w.ACCENT, on_click=self._review_primary)
        review_footer = w.widget_of(w.hbox("stretch", self.review_back, self.review_primary,
                                           spacing=8, margins=(24, 12, 24, 16)))
        self.review_page = QWidget()
        self.review_page.setLayout(w.vbox(self.review, fluentqt.Divider(Qt.Horizontal), review_footer, spacing=0))
        self.stack.addWidget(self.review_page)

        self.pending_box = QWidget()
        self.pending_box.setMaximumWidth(w.PAGE_MAX_WIDTH)
        self.pending_holder = QVBoxLayout(self.pending_box)
        self.pending_holder.setContentsMargins(40, 16, 40, 0)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(self.pending_box)
        col.addWidget(self.stack, 1)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self.nav)
        root.addWidget(fluentqt.Divider(Qt.Vertical))
        root.addLayout(col, 1)

        self.nav.selected.connect(self._show)
        model.changed.connect(self._update_pending)
        model.run_changed.connect(self._run_changed)
        model.drift_changed.connect(self._drift_changed)
        self.current = "dashboard"
        self.nav.select("dashboard")
        self._update_pending()
        model.refresh_drift(force=True)

        self.watcher = EnvironmentWatcher(model, lambda: self.isVisible() and not self.window().isMinimized(), self)
        self.watcher.changed.connect(self._outside_change)
        self.watcher.container_changed.connect(lambda _action: self._outside_change())
        QCoreApplication.instance().aboutToQuit.connect(self.watcher.stop)
        model.update_changed.connect(self.dashboard.show_drift)
        if isinstance(model.runner, SystemRunner):  # never from demo mode or tests
            model.check_update()

    def _outside_change(self) -> None:
        self.model.refresh_drift(force=True)
        if self.stack.currentWidget() is self.dashboard and not self.model.applying:
            self.dashboard.refresh(quiet=True)

    def _show(self, key: str) -> None:
        self.current = key
        self.stack.setCurrentWidget(self.pages[key])
        if key == "dashboard":
            self.dashboard.refresh()
        elif key == "activity":
            self.activity.refresh()
        elif key == "settings":
            self.settings.sync()
        self._update_pending()
        self.model.refresh_drift()

    def _update_pending(self) -> None:
        w.clear_layout(self.pending_holder)
        self.pending_box.setVisible(False)
        for key, _, _, prefixes in NAV:
            if prefixes:
                count = sum(1 for i in self.model.errors() if i.path.split(".")[0].split("[")[0] in prefixes)
                self.nav.items[key].set_badges(count, len(self.model.drift_in(NAV_GROUPS[key])))
        if self.stack.currentWidget() is self.review_page:
            return
        run_bar = self._run_bar()
        if run_bar is not None:
            self.pending_holder.addWidget(run_bar)
            self.pending_box.setVisible(True)
        drift_bar = self._drift_bar()
        if drift_bar is not None:
            self.pending_holder.addWidget(drift_bar)
            self.pending_box.setVisible(True)
        pending = self.model.pending_keys()
        if not pending:
            return
        has_errors = bool(self.model.errors())
        applying = self.model.applying
        actions = w.widget_of(w.hbox(
            w.button("Discard", on_click=self.model.discard),
            w.button("Review & apply", style=w.ACCENT, enabled=not (has_errors or applying),
                     on_click=self._open_review),
            spacing=8))
        n = len(pending)
        message = ("Fix the errors first." if has_errors else "Apply them when the current apply finishes."
                   if applying else "Nothing changes on this computer until you apply.")
        bar = w.info_bar(w.SEV_ERROR if has_errors else w.SEV_INFO,
                         f"{n} pending change{'s' if n != 1 else ''}", message, actions)
        self.pending_holder.addWidget(bar)
        self.pending_box.setVisible(True)

    def _drift_bar(self) -> QWidget | None:
        """On Workspace, Docker and Shortcuts: what changed there outside the app."""
        group = NAV_GROUPS.get(self.current)
        items = self.model.drift_in(group) if group else []
        if not items or self.model.applying:
            return None
        return drift_bar(items, w.button("Review & apply", on_click=self._open_review))

    def _drift_changed(self) -> None:
        self._update_pending()
        self.dashboard.show_drift()
        self.workspace_form.refresh()

    def _run_bar(self) -> QWidget | None:
        """The apply keeps showing while you look at other pages, and its result until you open it."""
        run = self.model.run
        if run is None or run.view is not self.review or (not run.active and run.seen):
            return None
        if run.active:
            text = "Stopping…" if run.state == "stopping" else \
                f"Task {min(run.done + 1, run.total)} of {run.total}" + (f" · {run.task}" if run.task else "")
            return w.info_bar(w.SEV_INFO, "Applying changes", text,
                              w.button("Show progress", on_click=self.show_review))
        if run.state == "done":
            return w.info_bar(w.SEV_SUCCESS, "Changes applied", "", w.button("View", on_click=self.show_review))
        return w.info_bar(w.SEV_ERROR, "Apply failed", run.task or "",
                          w.button("View", on_click=self.show_review))

    def _run_changed(self) -> None:
        applying = self.model.applying
        self.dashboard.set_busy(applying)
        self.docker_rebuild.setEnabled(not applying)
        self.settings.set_busy(applying)
        self._update_pending()
        if not applying:
            self.model.refresh_drift(force=True)
        if not applying and self.stack.currentWidget() is self.dashboard:
            self.dashboard.refresh()

    def show_review(self) -> None:
        self.stack.setCurrentWidget(self.review_page)
        self._update_pending()
        self.model.mark_run_seen()

    def _open_review(self, ops: list[Op] | None = None) -> None:
        if self.model.applying:
            self.show_review()
            return
        self.show_review()
        if ops is None:
            self.review.plan()
        else:
            self.review.run_ops(ops)

    def _rebuild(self) -> None:
        r = self.model.resolved
        op = Op(docker_mod.BUILD_ID, "Docker", "Build image", r.image, "create", docker_mod.build_action)
        self._open_review([op])

    def _review_primary(self) -> None:
        state = self.review.state
        if state == "ready":
            self.review.apply()
        elif state == "failed":
            self.review.retry()
        else:
            self._leave_review()

    def _leave_review(self) -> None:
        self.nav.select(self.current if self.current in self.pages else "dashboard")

    def _update_review_footer(self) -> None:
        state = self.review.state
        self.review_primary.setText({"failed": "Retry", "done": "Done", "empty": "Done"}.get(state, "Apply"))
        self.review_primary.setEnabled(self.review.primary_enabled)
        self.review_back.setEnabled(not self.review.busy)
