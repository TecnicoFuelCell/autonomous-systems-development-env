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
from pathlib import Path
from typing import Callable, Protocol

from tfc_devenman.config import Resolved
from tfc_devenman.errors import ErrorCatalog, FriendlyError, TaskError
from tfc_devenman.paths import AppPaths
from tfc_devenman.platform import PlatformInfo
from tfc_devenman.runner import Runner
from tfc_devenman.state import State

GROUPS = ("Settings", "Workspace", "Docker", "Shortcuts")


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
    tfc_command: list[str] = field(default_factory=lambda: [sys.executable, "-m", "tfc_devenman"])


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
    from tfc_devenman.modules import desktop, docker, folders, repos, shell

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


class ApplyBusy(Exception):
    """Another apply (this app or `tfc apply`) is running."""

    def __init__(self, owner: str):
        super().__init__(owner)
        self.error = FriendlyError("Another apply is running",
                                   f"{owner} is applying changes. Wait for it to finish, then retry.", id="busy")


@dataclass
class Recovery:
    """What was cleaned up after a run that was interrupted (app closed, power loss)."""

    op_title: str | None
    removed: list[str]


def recover_interrupted(ctx: Context) -> Recovery | None:
    """Clean leftovers of an interrupted run. Call while holding the run lock."""
    import shutil

    from tfc_devenman import activity

    removed = []
    code = ctx.resolved.code_dir
    if code.is_dir():
        for partial in code.glob(".*.tfc-partial"):
            shutil.rmtree(partial, ignore_errors=True)
            removed.append(str(partial))
    run = ctx.state.data.pop("run", None)
    if run is None and not removed:
        return None
    if run and run.get("log"):
        activity.finish_run(Path(run["log"]), interrupted=True)
    ctx.state.save(ctx.paths)
    return Recovery(run.get("title") if run else None, removed)


def check_interrupted(ctx: Context) -> tuple[Recovery | None, str | None]:
    """At startup: (recovery done, owner of a run in progress elsewhere)."""
    from tfc_devenman.runlock import LockBusy, RunLock

    lock = RunLock(ctx.paths)
    try:
        lock.acquire("startup check")
    except LockBusy as busy:
        return None, busy.owner
    try:
        ctx.state = State.load(ctx.paths)
        return recover_interrupted(ctx), None
    finally:
        lock.release()


def apply(ops: list[Op], ctx: Context, listener: Listener | None = None, kind: str = "apply") -> list[OpResult]:
    """Run ops in order under the run lock, journaling progress so an interruption is recoverable."""
    from tfc_devenman import activity
    from tfc_devenman.runlock import LockBusy, RunLock

    lock = RunLock(ctx.paths)
    try:
        lock.acquire(f"tfc-devenman {kind}")
    except LockBusy as busy:
        raise ApplyBusy(busy.owner) from None
    try:
        ctx.state = State.load(ctx.paths)  # another process may have applied since planning
        recover_interrupted(ctx)
        log = activity.start_run(ctx.paths, ops, kind)
        run = {"log": str(log), "title": None}
        ctx.state.data["run"] = run
        ctx.state.save(ctx.paths)
        results = _run_ops(ops, ctx, listener or NullListener(), run, log)
        activity.finish_run(log, results=results)
        ctx.state.data.pop("run", None)
        ctx.state.save(ctx.paths)
        return results
    finally:
        lock.release()


def _run_ops(ops: list[Op], ctx: Context, listener: Listener, run: dict, log) -> list[OpResult]:
    from tfc_devenman import activity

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
        run["title"] = op.title
        ctx.state.save(ctx.paths)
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
        run["title"] = None
        ctx.state.save(ctx.paths)
        results.append(result)
        activity.update_run(log, results + [OpResult(o, Status.WAITING) for o in ops[len(results):]])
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
