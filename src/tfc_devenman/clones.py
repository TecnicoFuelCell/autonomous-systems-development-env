"""Find repositories that are already cloned in the repositories folder."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from tfc_devenman.catalog import Repo
from tfc_devenman.runner import Runner


@dataclass
class Clone:
    path: Path
    remote: str
    branch: str


@dataclass
class Found:
    repo_id: str
    clone: Clone
    folder_differs: bool   # cloned under another folder name than configured


@dataclass
class Conflict:
    repo_id: str
    clone: Clone           # the configured folder holds a different repository


def normalize_url(url: str) -> str:
    """git@github.com:Org/Repo.git, https://github.com/Org/Repo -> github.com/org/repo."""
    u = url.strip()
    u = re.sub(r"^(ssh://|https?://|git://)", "", u)
    u = re.sub(r"^[^@/]+@", "", u)
    u = u.replace(":", "/", 1) if ":" in u.split("/", 1)[0] else u
    u = re.sub(r"\.git/?$", "", u.rstrip("/"))
    return u.lower()


def read_clone(runner: Runner, path: Path) -> Clone | None:
    if not (path / ".git").exists():
        return None
    remote = runner.run(["git", "-C", str(path), "remote", "get-url", "origin"], timeout=10)
    branch = runner.run(["git", "-C", str(path), "rev-parse", "--abbrev-ref", "HEAD"], timeout=10)
    return Clone(path, remote.stdout.strip() if remote.ok else "", branch.stdout.strip() if branch.ok else "")


def scan(runner: Runner, code_dir: Path, repos: list[Repo]) -> tuple[dict[str, Found], dict[str, Conflict]]:
    """Clones in code_dir matched to repositories by remote URL."""
    found: dict[str, Found] = {}
    conflicts: dict[str, Conflict] = {}
    if not code_dir.is_dir():
        return found, conflicts
    by_url = {normalize_url(r.url): r for r in repos if r.url}
    clones = [c for c in (read_clone(runner, d) for d in sorted(code_dir.iterdir()) if d.is_dir()) if c]
    for clone in clones:
        repo = by_url.get(normalize_url(clone.remote)) if clone.remote else None
        if repo is None:
            continue
        current = found.get(repo.id)
        exact = clone.path.name == repo.folder
        if current is None or (exact and current.folder_differs):
            found[repo.id] = Found(repo.id, clone, folder_differs=not exact)
    for repo in repos:
        if repo.id in found:
            continue
        clone = next((c for c in clones if c.path.name == repo.folder), None)
        if clone is not None:
            conflicts[repo.id] = Conflict(repo.id, clone)
    return found, conflicts
