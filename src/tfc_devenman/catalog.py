"""Repository catalog (data/repos.json) merged with the user's overrides and extra repos."""

from __future__ import annotations

import json
from dataclasses import dataclass, fields
from importlib import resources
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Repo:
    id: str
    name: str
    url: str
    branch: str | dict
    folder: str
    submodules: bool = False
    workspace: str = "."
    enabled: bool = True
    role: str | None = None
    compose_service: str | None = None
    extra: bool = False

    def branch_for(self, platform: str | None) -> str:
        if isinstance(self.branch, dict):
            if platform and platform in self.branch:
                return self.branch[platform]
            return next(iter(self.branch.values()))
        return self.branch


REPO_FIELDS = {f.name for f in fields(Repo)}


def load_catalog(path: Path | None = None) -> list[dict[str, Any]]:
    if path is None:
        text = resources.files("tfc_devenman").joinpath("data/repos.json").read_text(encoding="utf-8")
    else:
        text = Path(path).read_text(encoding="utf-8")
    return json.loads(text)["repos"]


def _make(entry: dict[str, Any], extra: bool) -> Repo:
    data = {k: v for k, v in entry.items() if k in REPO_FIELDS}
    data.setdefault("name", data.get("id", ""))
    data["extra"] = extra
    return Repo(**data)


def effective_repos(catalog: list[dict[str, Any]], repos_cfg: dict[str, Any]) -> list[Repo]:
    """Catalog entries with per-id overrides applied, followed by the user's extra repos."""
    out = []
    for entry in catalog:
        merged = dict(entry)
        merged.update(repos_cfg.get(entry["id"], {}) or {})
        out.append(_make(merged, extra=False))
    for entry in repos_cfg.get("extra", []) or []:
        out.append(_make(dict(entry), extra=True))
    return out
