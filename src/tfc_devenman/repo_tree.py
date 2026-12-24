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
MAX_SUGGESTION_DEPTH = 2  # "ros2_ws" or "apps/ros2_ws"; deeper matches are packages, not the root


@dataclass
class RepoTree:
    dirs: list[str] = field(default_factory=list)      # every folder, POSIX paths relative to the repo
    files: list[str] = field(default_factory=list)
    submodules: list[str] = field(default_factory=list)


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


def candidates(tree: RepoTree) -> tuple[list[str], list[str]]:
    """Suggested ROS workspace roots, then every other folder ("." is the repository itself).

    A workspace root is a short path whose folder name contains "ros2" (ros2_ws,
    ros2-vehicle); folders inside one are its packages, not another workspace.
    """
    visible = sorted({d for d in tree.dirs + tree.submodules if not any(p.startswith(".") for p in d.split("/"))})
    named = sorted((d for d in visible if "ros2" in posixpath.basename(d).lower()
                    and d.count("/") < MAX_SUGGESTION_DEPTH), key=lambda p: (p.count("/"), len(p), p))
    suggested: list[str] = []
    for d in named:
        if not any(d.startswith(s + "/") for s in suggested):
            suggested.append(d)
    suggested = suggested or ["."]
    others = ([] if "." in suggested else ["."]) + \
        [d for d in visible if d not in suggested and d.count("/") < MAX_DEPTH]
    return suggested, others
