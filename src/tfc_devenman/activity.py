"""History of applied changes and builds, shown on the Activity page.

A run file is written when the run starts and updated after every task, so a
run cut short (app closed, power loss) still shows what happened; it is then
marked interrupted on the next start.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from tfc_devenman.paths import AppPaths, write_text_atomic
from tfc_devenman.plan import Op, OpResult, Status

MAX_OUTPUT_LINES = 2000


@dataclass
class Run:
    path: Path
    kind: str
    started: datetime
    counts: dict[str, int]
    tasks: list[dict]
    state: str = "finished"   # running | finished | interrupted

    @property
    def status(self) -> str:
        if self.state == "interrupted":
            return "interrupted"
        if self.state == "running":
            return "running"
        if self.counts.get("failed"):
            return "failed"
        if self.counts.get("warning"):
            return "warning"
        return "done"

    def output(self) -> list[str]:
        lines: list[str] = []
        for t in self.tasks:
            lines.append(f"── {t['group']} · {t['title']} ({t['status']})")
            lines.extend(t.get("output", []))
        return lines


def _task(r: OpResult) -> dict:
    return {
        "id": r.op.id,
        "group": r.op.group,
        "title": r.op.title,
        "detail": r.op.detail,
        "status": r.status.value,
        "duration": round(r.duration, 1),
        "warning": r.warning,
        "error": None if r.error is None else {"title": r.error.title, "fix": r.error.fix},
        "output": r.output[-MAX_OUTPUT_LINES:],
    }


def _write(path: Path, payload: dict) -> None:
    write_text_atomic(path, json.dumps(payload, indent=1) + "\n")


def start_run(paths: AppPaths, ops: list[Op], kind: str = "apply", started: datetime | None = None) -> Path:
    started = started or datetime.now()
    path = paths.logs_dir / f"{started:%Y%m%d-%H%M%S}-{kind}.json"
    n = 2
    while path.exists():
        path = paths.logs_dir / f"{started:%Y%m%d-%H%M%S}-{kind}-{n}.json"
        n += 1
    tasks = [_task(OpResult(op, Status.WAITING)) for op in ops]
    _write(path, {"kind": kind, "started": started.isoformat(timespec="seconds"), "state": "running",
                  "counts": {"waiting": len(ops)}, "tasks": tasks})
    return path


def _counts(tasks: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for t in tasks:
        counts[t["status"]] = counts.get(t["status"], 0) + 1
    return counts


def update_run(path: Path, results: list[OpResult]) -> None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    payload["tasks"] = [_task(r) for r in results]
    payload["counts"] = _counts(payload["tasks"])
    _write(path, payload)


def finish_run(path: Path, results: list[OpResult] | None = None, interrupted: bool = False) -> None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if results is not None:
        payload["tasks"] = [_task(r) for r in results]
    if interrupted:
        first = next((t for t in payload["tasks"] if t["status"] in ("running", "waiting")), None)
        if first is not None:
            first["status"] = "failed"
            first["error"] = {"title": "Interrupted", "fix": "The app stopped during this task. "
                              "Nothing was left half-done; apply again to continue."}
    payload["counts"] = _counts(payload["tasks"])
    payload["state"] = "interrupted" if interrupted else "finished"
    _write(path, payload)


def write_run(paths: AppPaths, results: list[OpResult], kind: str = "apply",
              started: datetime | None = None) -> Path:
    """Record a completed run in one go."""
    path = start_run(paths, [r.op for r in results], kind, started)
    finish_run(path, results)
    return path


def list_runs(paths: AppPaths, limit: int = 50) -> list[Run]:
    if not paths.logs_dir.is_dir():
        return []
    runs = []
    for p in sorted(paths.logs_dir.glob("*.json"), reverse=True)[:limit]:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            runs.append(Run(p, data.get("kind", "apply"), datetime.fromisoformat(data["started"]),
                            data.get("counts", {}), data.get("tasks", []), data.get("state", "finished")))
        except (OSError, ValueError, KeyError):
            continue
    return runs


def has_failures(results: list[OpResult]) -> bool:
    return any(r.status == Status.FAILED for r in results)
