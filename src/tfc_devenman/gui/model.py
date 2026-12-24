"""App state: the user's settings being edited, validation, saving and drafts."""

from __future__ import annotations

import copy
import json
import time
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from tfc_devenman import config as cfg
from tfc_devenman.errors import ErrorCatalog
from tfc_devenman.paths import AppPaths, read_text, write_text_atomic
from tfc_devenman.plan import Context
from tfc_devenman.platform import PlatformInfo
from tfc_devenman.runner import Runner
from tfc_devenman.state import State

# Wizard step for each settings section (used for the stepper error state).
STEP_PREFIXES = {
    0: ("layout", "repos"),
    1: ("container", "image", "platform"),
    2: ("shell", "desktop"),
}
UI_KEYS = ("ui",)
DRIFT_INTERVAL = 5.0  # seconds between checks for changes made outside the app


def _get(data: dict, dotted: str, default=None):
    node: Any = data
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def _set(data: dict, dotted: str, value) -> dict:
    out = copy.deepcopy(data)
    node = out
    parts = dotted.split(".")
    for part in parts[:-1]:
        nxt = node.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            node[part] = nxt
        node = nxt
    node[parts[-1]] = copy.deepcopy(value)
    return out


def _flatten(data: dict, prefix: str = "") -> dict[str, Any]:
    out = {}
    for k, v in data.items():
        key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict) and v:
            out.update(_flatten(v, key))
        else:
            out[key] = v
    return out


@dataclass
class RunInfo:
    """The apply in progress (or the last one), shown in the title bar on every page."""

    view: object              # the ReviewApplyView running it
    state: str                # running | stopping | done | failed
    total: int
    done: int = 0
    task: str | None = None   # current task, or the error title when failed
    seen: bool = False        # the user looked at the result

    @property
    def active(self) -> bool:
        return self.state in ("running", "stopping")


class SetupModel(QObject):
    changed = Signal()
    run_changed = Signal()
    drift_changed = Signal()
    drift_checked = Signal()  # after every check, changed or not
    update_changed = Signal()

    def __init__(self, paths: AppPaths, runner: Runner, platform: PlatformInfo,
                 tfc_command: list[str] | None = None):
        super().__init__()
        self.paths = paths
        self.runner = runner
        self.platform = platform
        self.errors_catalog = ErrorCatalog.load()
        self._tfc_command = tfc_command
        self.load_error: str | None = None
        self.branch_cache: dict[str, list[str]] = {}
        self.tree_cache: dict[tuple[str, str], object] = {}
        self.found_clones: dict = {}      # repo id -> clones.Found
        self.clone_conflicts: dict = {}   # repo id -> clones.Conflict
        self.adopted: list[str] = []      # repos switched to an existing clone's folder
        self.run: RunInfo | None = None
        self.recovery = None              # plan.Recovery after an interrupted apply
        self.drift: list = []             # drift.Drift: what no longer matches the saved settings
        self.update_release = None        # update.Release when a newer version of the app exists
        self._drift_checking = False
        self._drift_again = False
        self._drift_at = 0.0
        self._scanned_dir = None
        self._scan_timer = QTimer(self)
        self._scan_timer.setSingleShot(True)
        self._scan_timer.setInterval(300)
        self._scan_timer.timeout.connect(self.rescan_clones)
        try:
            saved = cfg.load_overrides(paths)
        except cfg.ConfigError as exc:
            self.load_error = str(exc)
            saved = None
        self.has_config = saved is not None
        self.saved: dict = saved or {}
        draft = None
        if not self.has_config:
            try:
                draft = cfg.load_overrides(paths, draft=True)
            except cfg.ConfigError:
                draft = None
        self.has_draft = draft is not None
        self.overrides: dict = copy.deepcopy(draft if draft is not None else self.saved)
        self._draft_timer = QTimer(self)
        self._draft_timer.setSingleShot(True)
        self._draft_timer.setInterval(400)
        self._draft_timer.timeout.connect(self.save_draft)
        self._recompute()
        self._scan_timer.start()

    @property
    def tfc_command(self) -> list[str]:
        """Follows installing the app, so launchers written afterwards use the installed copy."""
        from tfc_devenman import install

        return self._tfc_command or install.tfc_command(self.paths)

    # ---------------------------------------------------------------- apply in progress
    @property
    def applying(self) -> bool:
        return self.run is not None and self.run.active

    def update_run(self, view, **fields) -> None:
        """Start (view differs or no run) or update the run shown in the title bar."""
        if self.run is None or self.run.view is not view:
            self.run = RunInfo(view, fields.pop("state", "running"), fields.pop("total", 0))
        for k, v in fields.items():
            setattr(self.run, k, v)
        self.run_changed.emit()

    def mark_run_seen(self) -> None:
        if self.run is not None and not self.run.active and not self.run.seen:
            self.run.seen = True
            self.run_changed.emit()

    # ---------------------------------------------------------------- app updates
    def check_update(self, force: bool = False, on_done=None) -> None:
        """Ask GitHub for a newer release in the background (at most daily unless forced)."""
        from tfc_devenman import update
        from tfc_devenman.gui.workers import run_async

        paths = self.paths

        def work():
            try:
                return update.check(paths, force), None
            except update.UpdateError as exc:
                return None, exc

        def done(result) -> None:
            release, error = result
            if error is None and release != self.update_release:
                self.update_release = release
                self.update_changed.emit()
            if on_done:
                on_done(release, error)

        run_async(work, done)

    # ---------------------------------------------------------------- changed outside the app
    def drift_in(self, group: str) -> list:
        return [d for d in self.drift if d.group == group]

    def refresh_drift(self, force: bool = False) -> None:
        """Compare the computer with the saved settings in the background (at most every few seconds)."""
        from tfc_devenman import drift
        from tfc_devenman.gui.workers import run_async

        if not self.has_config or self.applying:
            return
        if self._drift_checking:
            self._drift_again = self._drift_again or force  # changed during this check: look once more after it
            return
        if not force and time.monotonic() - self._drift_at < DRIFT_INTERVAL:
            return
        ctx = Context(resolved=self.saved_resolved(), paths=self.paths, state=State.load(self.paths),
                      runner=self.runner, errors=self.errors_catalog, platform=self.platform,
                      tfc_command=self.tfc_command)
        self._drift_checking = True
        run_async(lambda: drift.detect(ctx), self._drift_checked, lambda _trace: self._drift_checked(None))

    def saved_resolved(self) -> cfg.Resolved:
        """The saved settings resolved (what the computer should match), ignoring unsaved edits."""
        resolved, _issues = cfg.resolve(cfg.effective_config(self.saved), self.paths.home, self.platform.platform)
        return resolved

    def _drift_checked(self, items) -> None:
        self._drift_checking = False
        self._drift_at = time.monotonic()
        if items is not None and not self.applying and items != self.drift:
            self.drift = items
            self.drift_changed.emit()
            self.rescan_clones()  # the clones found earlier may be gone
        self.drift_checked.emit()
        if self._drift_again:
            self._drift_again = False
            self.refresh_drift(force=True)

    # ---------------------------------------------------------------- values
    def _recompute(self) -> None:
        self.effective = cfg.effective_config(self.overrides)
        self.resolved, issues = cfg.resolve(self.effective, self.paths.home, self.platform.platform)
        self.issues = cfg.validate(self.resolved, issues)
        if hasattr(self, "_scan_timer") and self.resolved.code_dir != self._scanned_dir:
            self._scan_timer.start()

    # ---------------------------------------------------------------- existing clones
    def rescan_clones(self) -> None:
        """Look for repositories already cloned in the repositories folder (background)."""
        from tfc_devenman import clones
        from tfc_devenman.gui.workers import run_async

        code_dir = self.resolved.code_dir
        self._scanned_dir = code_dir
        repos = list(self.resolved.repos)
        run_async(lambda: (code_dir, clones.scan(self.runner, code_dir, repos)), self._clones_scanned)

    def _clones_scanned(self, result) -> None:
        code_dir, (found, conflicts) = result
        if code_dir != self.resolved.code_dir:
            return  # the folder changed meanwhile; a new scan is queued
        self.found_clones, self.clone_conflicts = found, conflicts
        adopt = {f"repos.{rid}.folder": f.clone.path.name for rid, f in found.items()
                 if f.folder_differs and not (self.resolved.repo(rid) and self.resolved.repo(rid).extra)}
        self.adopted = [k.split(".")[1] for k in adopt]
        if adopt:
            self.set_many(adopt)
            for rid in self.adopted:
                self.found_clones[rid].folder_differs = False
        self.changed.emit()

    def get(self, dotted: str, default=None):
        return _get(self.effective, dotted, default)

    def is_customized(self, dotted: str) -> bool:
        return cfg.is_customized(self.overrides, dotted)

    def set(self, dotted: str, value) -> None:
        self.set_many({dotted: value})

    def set_many(self, values: dict[str, Any]) -> None:
        """Change several values as one edit (one validation pass, one changed signal)."""
        effective = self.effective
        for dotted, value in values.items():
            effective = _set(effective, dotted, value)
        self._replace(cfg.diff(effective, cfg.load_defaults()))

    def reset(self, dotted: str) -> None:
        self._replace(cfg.reset_value(self.overrides, dotted))

    def replace(self, overrides: dict) -> None:
        self._replace(copy.deepcopy(overrides))

    def _replace(self, overrides: dict) -> None:
        overrides.pop("version", None)
        if overrides == self.overrides:
            return
        self.overrides = overrides
        self._recompute()
        if not self.has_config:
            self._draft_timer.start()
        self.changed.emit()

    def set_ui(self, key: str, value) -> None:
        """Preferences apply and persist immediately (never a pending change)."""
        self.set(f"ui.{key}", value)
        if self.has_config:
            self.saved = _set(self.saved, f"ui.{key}", value)
            self.saved = cfg.diff(cfg.effective_config(self.saved), cfg.load_defaults())
            cfg.save_overrides(self.paths, cfg.effective_config(self.saved))

    # ---------------------------------------------------------------- issues
    def errors(self) -> list[cfg.Issue]:
        return cfg.errors_only(self.issues)

    def issue_at(self, path: str) -> str | None:
        return next((i.message for i in self.errors() if i.path == path), None)

    def issues_under(self, prefix: str) -> list[cfg.Issue]:
        return [i for i in self.errors() if i.path == prefix or i.path.startswith(prefix + ".")
                or i.path.startswith(prefix + "[")]

    def step_has_errors(self, step: int) -> bool:
        prefixes = STEP_PREFIXES.get(step, ())
        return any(i.path.split(".")[0].split("[")[0] in prefixes for i in self.errors())

    # ---------------------------------------------------------------- saving
    def pending_keys(self) -> list[str]:
        a = {k: v for k, v in _flatten(self.overrides).items() if not k.startswith(UI_KEYS)}
        b = {k: v for k, v in _flatten(self.saved).items() if not k.startswith(UI_KEYS)}
        return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))

    def unsaved(self) -> bool:
        """Settings differ from the saved file (or nothing is saved yet)."""
        return not self.has_config or bool(self.pending_keys())

    def save(self) -> None:
        cfg.save_overrides(self.paths, self.effective)
        self.mark_saved(self.overrides)

    def mark_saved(self, overrides: dict) -> None:
        """`overrides` were written to the config file (by save or the Save settings task)."""
        self.saved = copy.deepcopy(overrides)
        self.has_config = True
        self.paths.draft_file.unlink(missing_ok=True)
        self.wizard_state_file().unlink(missing_ok=True)
        self.changed.emit()

    def discard(self) -> None:
        self._replace(copy.deepcopy(self.saved))

    def save_draft(self) -> None:
        if not self.has_config:
            cfg.save_overrides(self.paths, self.effective, draft=True)

    def wizard_state_file(self):
        return self.paths.config_dir / "wizard.json"

    def wizard_step(self) -> int:
        text = read_text(self.wizard_state_file())
        try:
            return int(json.loads(text)["step"]) if text else 0
        except (ValueError, KeyError, TypeError):
            return 0

    def save_wizard_step(self, step: int) -> None:
        write_text_atomic(self.wizard_state_file(), json.dumps({"step": step}) + "\n")

    # ---------------------------------------------------------------- context
    def context(self) -> Context:
        return Context(resolved=self.resolved, paths=self.paths, state=State.load(self.paths),
                       runner=self.runner, errors=self.errors_catalog, platform=self.platform,
                       tfc_command=self.tfc_command)
