"""Friendly error messages from the data catalog (data/errors.json)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path


@dataclass
class FriendlyError:
    title: str
    fix: str
    command: str | None = None
    help_url: str | None = None
    detail: str | None = None
    id: str | None = None

    def lines(self) -> list[str]:
        out = [self.fix] if self.fix else []
        if self.command:
            out.append(f"Run: {self.command}")
        if self.help_url:
            out.append(f"Help: {self.help_url}")
        return out


class TaskError(Exception):
    """A task failed; carries the message to show."""

    def __init__(self, error: FriendlyError, output: str = ""):
        super().__init__(error.title)
        self.error = error
        self.output = output


class _SafeDict(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def last_error_line(text: str) -> str | None:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for ln in reversed(lines):
        if "error" in ln.lower() or "fatal" in ln.lower():
            return ln
    return lines[-1] if lines else None


class ErrorCatalog:
    def __init__(self, entries: list[dict]):
        self.entries = [(e, re.compile(e["pattern"], re.IGNORECASE)) for e in entries]

    @classmethod
    def load(cls, path: Path | None = None) -> "ErrorCatalog":
        if path is None:
            text = resources.files("tfc_devenman").joinpath("data/errors.json").read_text(encoding="utf-8")
        else:
            text = Path(path).read_text(encoding="utf-8")
        return cls(json.loads(text)["errors"])

    def match(self, text: str, **values: str) -> FriendlyError | None:
        fmt = _SafeDict(values)
        for entry, rx in self.entries:
            if rx.search(text):
                return FriendlyError(
                    title=entry["title"].format_map(fmt),
                    fix=entry.get("fix", "").format_map(fmt),
                    command=entry.get("command"),
                    help_url=entry.get("help_url"),
                    detail=last_error_line(text),
                    id=entry["id"],
                )
        return None

    def describe(self, task: str, text: str, **values: str) -> FriendlyError:
        """Known error, or a generic '<task> failed' with the last error line."""
        known = self.match(text, **values)
        if known:
            return known
        detail = last_error_line(text)
        return FriendlyError(title=f"{task} failed", fix=detail or "See the output for details.",
                             detail=detail, id="unknown")
