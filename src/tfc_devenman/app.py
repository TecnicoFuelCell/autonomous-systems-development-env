"""Load everything the CLI and GUI need from the saved config."""

from __future__ import annotations

from dataclasses import dataclass

from tfc_devenman import config as cfg, install
from tfc_devenman.errors import ErrorCatalog
from tfc_devenman.paths import AppPaths
from tfc_devenman.plan import Context
from tfc_devenman.platform import PlatformInfo, detect
from tfc_devenman.runner import Runner, SystemRunner
from tfc_devenman.state import State


@dataclass
class Loaded:
    ctx: Context
    overrides: dict
    has_config: bool
    issues: list[cfg.Issue]

    @property
    def errors_in_config(self) -> list[cfg.Issue]:
        return cfg.errors_only(self.issues)


def load(paths: AppPaths | None = None, runner: Runner | None = None,
         platform: PlatformInfo | None = None, draft: bool = False) -> Loaded:
    paths = paths or AppPaths.for_user()
    runner = runner or SystemRunner()
    overrides = cfg.load_overrides(paths, draft=draft)
    has_config = overrides is not None
    overrides = overrides or {}
    effective = cfg.effective_config(overrides)
    platform = platform or detect(runner)
    resolved, issues = cfg.resolve(effective, paths.home, platform.platform)
    issues = cfg.validate(resolved, issues)
    ctx = Context(resolved=resolved, paths=paths, state=State.load(paths), runner=runner,
                  errors=ErrorCatalog.load(), platform=platform, tfc_command=install.tfc_command(paths))
    return Loaded(ctx, overrides, has_config, issues)
