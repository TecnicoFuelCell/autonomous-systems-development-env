from __future__ import annotations

from pathlib import Path

import pytest

from tfc_devenman import config as cfg
from tfc_devenman.errors import ErrorCatalog
from tfc_devenman.paths import AppPaths
from tfc_devenman.plan import Context
from tfc_devenman.platform import PlatformInfo
from tfc_devenman.runner import FakeRunner, Result
from tfc_devenman.state import State

DESKTOP = PlatformInfo("x86", "x86_64", "NVIDIA GeForce RTX 3060", "x86 (x86_64)")


@pytest.fixture
def home(tmp_path: Path) -> Path:
    h = tmp_path / "home"
    h.mkdir()
    return h


@pytest.fixture
def paths(home: Path) -> AppPaths:
    return AppPaths.for_user(home)


@pytest.fixture
def runner() -> FakeRunner:
    r = FakeRunner()
    # By default nothing exists in Docker yet.
    r.on(["docker", "image", "inspect"], Result(1, "", "Error: No such image"))
    r.on(["docker", "inspect"], Result(1, "", "Error: No such object"))
    r.on(["docker", "info"], Result(0, '{"nvidia":{},"runc":{}}'))  # Docker set up for NVIDIA GPUs
    return r


def make_ctx(paths: AppPaths, runner: FakeRunner, overrides: dict | None = None,
             platform: PlatformInfo = DESKTOP) -> Context:
    effective = cfg.effective_config(overrides or {})
    resolved, issues = cfg.resolve(effective, paths.home, platform.platform)
    problems = cfg.errors_only(cfg.validate(resolved, issues))
    assert not problems, problems
    return Context(resolved=resolved, paths=paths, state=State.load(paths), runner=runner,
                   errors=ErrorCatalog.load(), platform=platform, tfc_command=["/usr/bin/python3", "-m", "tfc_devenman"])


@pytest.fixture
def ctx(paths: AppPaths, runner: FakeRunner) -> Context:
    return make_ctx(paths, runner)


def fake_clone(cmd) -> Result:
    """git clone ... <url> <target>: create the target with a .git folder."""
    target = Path(cmd[-1])
    (target / ".git").mkdir(parents=True, exist_ok=True)
    return Result(0, "Cloning into...")


def add_compose_files(ctx: Context) -> None:
    """Simulate an existing docker repo clone with the new compose layout."""
    repo = ctx.resolved.docker_repo
    base = ctx.resolved.repo_path(repo)
    (base / ".git").mkdir(parents=True, exist_ok=True)
    (base / "compose.yaml").write_text("services: {}\n")
    (base / f"compose.{ctx.resolved.platform}.yaml").write_text("services: {}\n")
