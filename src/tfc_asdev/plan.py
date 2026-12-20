"""Plan the changes needed to match the config, then apply them in order.

Planning only inspects the machine, so it is safe to call any time (Review step,
tfc apply --dry-run). Applying stops at the first failed task; finished tasks
are kept, and tasks that depend on the failed one are reported as blocked.
Planning is idempotent, so retrying means planning and applying again.
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Protocol

from tfc_asdev.config import Resolved
from tfc_asdev.errors import ErrorCatalog, FriendlyError, TaskError
from tfc_asdev.paths import AppPaths
from tfc_asdev.platform import PlatformInfo
from tfc_asdev.runner import Runner
from tfc_asdev.state import State

GROUPS = ("Workspace", "Docker", "Shortcuts")


class Status(str, Enum):
    WAITING = "waiting"
    RUNNING = "running"
    DONE = "done"
    WARNING = "warning"
    FAILED = "failed"
    BLOCKED = "blocked"


@dataclass
class Op:
    id: str
    group: str
    title: str
    detail: str
    kind: str  # create | modify | remove | recreate | run
    action: Callable[["ApplyContext"], None]
    depends_on: tuple[str, ...] = ()
    destructive: bool = False


@dataclass
class OpResult:
    op: Op
    status: Status
    error: FriendlyError | None = None
    warning: str | None = None
    duration: float = 0.0
    output: list[str] = field(default_factory=list)


class Listener(Protocol):
    def on_start(self, op: Op) -> None: ...
    def on_output(self, op: Op, line: str) -> None: ...
    def on_progress(self, op: Op, current: int, total: int, text: str) -> None: ...
    def on_finish(self, result: OpResult) -> None: ...


class NullListener:
    def on_start(self, op): pass
    def on_output(self, op, line): pass
    def on_progress(self, op, current, total, text): pass
    def on_finish(self, result): pass


@dataclass
class Context:
    """Everything modules need to plan and apply."""

    resolved: Resolved
    paths: AppPaths
    state: State
    runner: Runner
    errors: ErrorCatalog
    platform: PlatformInfo
    tfc_command: list[str] = field(default_factory=lambda: [sys.executable, "-m", "tfc_asdev"])


@dataclass
class ApplyContext:
    ctx: Context
    listener: Listener
    op: Op
    result: OpResult

    def output(self, line: str) -> None:
        self.result.output.append(line)
        self.listener.on_output(self.op, line)

    def progress(self, current: int, total: int, text: str = "") -> None:
        self.listener.on_progress(self.op, current, total, text)

    def warn(self, message: str) -> None:
        if self.result.warning is None:
            self.result.warning = message

    def fail(self, error: FriendlyError) -> None:
        raise TaskError(error, "\n".join(self.result.output))


def build_plan(ctx: Context) -> list[Op]:
    from tfc_asdev.modules import desktop, docker, folders, repos, shell

    ops: list[Op] = []
    for module in (folders, repos, docker, shell, desktop):
        ops.extend(module.plan(ctx, ops))
    return ops


def _blocked_by(op: Op, failed: set[str], by_id: dict[str, Op]) -> bool:
    stack = list(op.depends_on)
    seen: set[str] = set()
    while stack:
        dep = stack.pop()
        if dep in failed:
            return True
        if dep in seen or dep not in by_id:
            continue
        seen.add(dep)
        stack.extend(by_id[dep].depends_on)
    return False


def apply(ops: list[Op], ctx: Context, listener: Listener | None = None) -> list[OpResult]:
    listener = listener or NullListener()
    ctx.runner.reset_cancel()
    by_id = {op.id: op for op in ops}
    results: list[OpResult] = []
    failed: set[str] = set()
    stopped = False
    for op in ops:
        if stopped:
            status = Status.BLOCKED if _blocked_by(op, failed, by_id) else Status.WAITING
            result = OpResult(op, status)
            results.append(result)
            listener.on_finish(result)
            continue
        result = OpResult(op, Status.RUNNING)
        listener.on_start(op)
        start = time.monotonic()
        actx = ApplyContext(ctx, listener, op, result)
        try:
            op.action(actx)
            result.status = Status.WARNING if result.warning else Status.DONE
        except TaskError as exc:
            result.status = Status.FAILED
            result.error = exc.error
            if ctx.runner.cancelled:
                result.error = FriendlyError("Stopped", "You stopped this task. Retry to continue.", id="cancelled")
        except Exception as exc:  # unexpected bug: still report it the same way
            result.status = Status.FAILED
            result.error = FriendlyError(title=f"{op.title} failed", fix=str(exc) or type(exc).__name__,
                                         id="unexpected")
        result.duration = time.monotonic() - start
        ctx.state.save(ctx.paths)
        results.append(result)
        listener.on_finish(result)
        if result.status == Status.FAILED:
            failed.add(op.id)
            stopped = True
    return results


def summary(results: list[OpResult]) -> dict[Status, int]:
    counts = {s: 0 for s in Status}
    for r in results:
        counts[r.status] += 1
    return counts
