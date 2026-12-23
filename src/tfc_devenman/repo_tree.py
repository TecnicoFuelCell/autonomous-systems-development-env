"""Folders in a repository branch, read without a full clone (for picking the ROS workspace)."""

from __future__ import annotations

import posixpath
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from tfc_devenman.modules.repos import GIT_ENV
from tfc_devenman.runner import Runner, clean_env

MAX_DEPTH = 4


@dataclass
class RepoTree:
    dirs: list[str] = field(default_factory=list)      # every folder, POSIX paths relative to the repo
    files: list[str] = field(default_factory=list)
    submodules: list[str] = field(default_factory=list)


@dataclass
class Candidate:
    path: str       # "." for the repository itself
    hint: str


def parse_ls_tree(output: str) -> RepoTree:
    """Parse `git ls-tree -r -t HEAD`: '<mode> <type> <sha>\\t<path>'."""
    tree = RepoTree()
    for line in output.splitlines():
        meta, _, path = line.partition("\t")
        parts = meta.split()
        if len(parts) < 2 or not path:
            continue
        kind = parts[1]
        if kind == "tree":
            tree.dirs.append(path)
        elif kind == "blob":
            tree.files.append(path)
        elif kind == "commit":
            tree.submodules.append(path)
    return tree


def read_branch(runner: Runner, url: str, branch: str, local_repo: Path | None = None) -> tuple[RepoTree | None, str]:
    """Folders of `branch`. Uses the local clone when present, otherwise a tree-only temporary clone."""
    env = clean_env(GIT_ENV)
    if local_repo is not None and (local_repo / ".git").exists():
        for ref in (f"origin/{branch}", branch):
            res = runner.run(["git", "-C", str(local_repo), "ls-tree", "-r", "-t", ref], env=env, timeout=30)
            if res.ok:
                return parse_ls_tree(res.stdout), ""
    tmp = Path(tempfile.mkdtemp(prefix="tfc-devenman-tree-"))
    try:
        target = tmp / "repo"
        res = runner.run(["git", "clone", "--depth", "1", "--filter=blob:none", "--no-checkout", "--single-branch",
                          "--branch", branch, url, str(target)], env=env, timeout=120)
        if not res.ok:
            return None, res.output
        res = runner.run(["git", "-C", str(target), "ls-tree", "-r", "-t", "HEAD"], env=env, timeout=30)
        if not res.ok:
            return None, res.output
        return parse_ls_tree(res.stdout), ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def candidates(tree: RepoTree) -> tuple[list[Candidate], list[str]]:
    """Suggested ROS workspaces first, then every other folder (hidden folders skipped)."""
    packages = [posixpath.dirname(f) or "." for f in tree.files if posixpath.basename(f) == "package.xml"]
    dirs = set(tree.dirs)
    suggested: list[Candidate] = []
    if packages or tree.submodules:
        n = len(packages)
        suggested.append(Candidate(".", f"{n} ROS package{'s' if n != 1 else ''}" if n else ""))
    for d in sorted(dirs, key=lambda p: (p.count("/"), p)):
        src = f"{d}/src"
        if src in dirs or any(s.startswith(src + "/") for s in tree.submodules):
            n = sum(1 for p in packages if p.startswith(src + "/"))
            n += sum(1 for s in tree.submodules if s.startswith(src + "/"))
            suggested.append(Candidate(d, f"{n} package{'s' if n != 1 else ''} in src/"))
    if not suggested:
        suggested.append(Candidate(".", ""))
    taken = {c.path for c in suggested}
    others = [d for d in sorted(dirs)
              if d not in taken and d.count("/") < MAX_DEPTH and not any(p.startswith(".") for p in d.split("/"))]
    return suggested, others
