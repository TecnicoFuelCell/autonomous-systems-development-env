"""Record of what tfc-devenman created, so a feature can be turned off cleanly."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from tfc_devenman.paths import AppPaths, read_text, write_text_atomic


@dataclass
class State:
    data: dict[str, Any] = field(default_factory=lambda: {"version": 1})

    @classmethod
    def load(cls, paths: AppPaths) -> "State":
        text = read_text(paths.state_file)
        if not text:
            return cls()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return cls()
        return cls(data if isinstance(data, dict) else {"version": 1})

    def save(self, paths: AppPaths) -> None:
        write_text_atomic(paths.state_file, json.dumps(self.data, indent=2, sort_keys=True) + "\n")

    def section(self, name: str) -> dict[str, Any]:
        return self.data.setdefault(name, {})

    def add_to_list(self, section: str, key: str, value: str) -> None:
        items = self.section(section).setdefault(key, [])
        if value not in items:
            items.append(value)

    def remove_from_list(self, section: str, key: str, value: str) -> None:
        items = self.section(section).get(key, [])
        if value in items:
            items.remove(value)
