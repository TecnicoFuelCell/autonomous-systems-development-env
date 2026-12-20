"""App state: the user's settings being edited, validation, saving and drafts."""

from __future__ import annotations

import copy
import json
import sys
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from tfc_asdev import config as cfg
from tfc_asdev.errors import ErrorCatalog
from tfc_asdev.paths import AppPaths, read_text, write_text_atomic
from tfc_asdev.plan import Context
from tfc_asdev.platform import PlatformInfo
from tfc_asdev.runner import Runner
from tfc_asdev.state import State

# Wizard step for each settings section (used for the stepper error state).
STEP_PREFIXES = {
    0: ("layout", "repos"),
    1: ("container", "image", "platform"),
    2: ("shell", "desktop"),
}
UI_KEYS = ("ui",)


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


class SetupModel(QObject):
    changed = Signal()

    def __init__(self, paths: AppPaths, runner: Runner, platform: PlatformInfo,
                 tfc_command: list[str] | None = None):
        super().__init__()
        self.paths = paths
        self.runner = runner
        self.platform = platform
        self.errors_catalog = ErrorCatalog.load()
        self.tfc_command = tfc_command or [sys.executable, "-m", "tfc_asdev"]
        self.load_error: str | None = None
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

    # ---------------------------------------------------------------- values
    def _recompute(self) -> None:
        self.effective = cfg.effective_config(self.overrides)
        self.resolved, issues = cfg.resolve(self.effective, self.paths.home, self.platform.platform)
        self.issues = cfg.validate(self.resolved, issues)

    def get(self, dotted: str, default=None):
        return _get(self.effective, dotted, default)

    def is_customized(self, dotted: str) -> bool:
        return cfg.is_customized(self.overrides, dotted)

    def set(self, dotted: str, value) -> None:
        effective = _set(self.effective, dotted, value)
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

    def save(self) -> None:
        cfg.save_overrides(self.paths, self.effective)
        self.saved = copy.deepcopy(self.overrides)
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
