"""History of applied changes and builds, shown on the Activity page."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from tfc_asdev.paths import AppPaths, write_text_atomic
from tfc_asdev.plan import OpResult, Status

MAX_OUTPUT_LINES = 2000


@dataclass
class Run:
    path: Path
    kind: str
    started: datetime
    counts: dict[str, int]
    tasks: list[dict]

    @property
    def status(self) -> str:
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


def write_run(paths: AppPaths, results: list[OpResult], kind: str = "apply",
              started: datetime | None = None) -> Path:
    started = started or datetime.now()
    counts: dict[str, int] = {}
    tasks = []
    for r in results:
        counts[r.status.value] = counts.get(r.status.value, 0) + 1
        tasks.append({
            "id": r.op.id,
            "group": r.op.group,
            "title": r.op.title,
            "detail": r.op.detail,
            "status": r.status.value,
            "duration": round(r.duration, 1),
            "warning": r.warning,
            "error": None if r.error is None else {"title": r.error.title, "fix": r.error.fix},
            "output": r.output[-MAX_OUTPUT_LINES:],
        })
    path = paths.logs_dir / f"{started:%Y%m%d-%H%M%S}-{kind}.json"
    payload = {"kind": kind, "started": started.isoformat(timespec="seconds"), "counts": counts, "tasks": tasks}
    write_text_atomic(path, json.dumps(payload, indent=1) + "\n")
    return path


def list_runs(paths: AppPaths, limit: int = 50) -> list[Run]:
    if not paths.logs_dir.is_dir():
        return []
    runs = []
    for p in sorted(paths.logs_dir.glob("*.json"), reverse=True)[:limit]:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            runs.append(Run(p, data.get("kind", "apply"), datetime.fromisoformat(data["started"]),
                            data.get("counts", {}), data.get("tasks", [])))
        except (OSError, ValueError, KeyError):
            continue
    return runs


def has_failures(results: list[OpResult]) -> bool:
    return any(r.status == Status.FAILED for r in results)
