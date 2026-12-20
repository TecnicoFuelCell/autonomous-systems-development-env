"""Clone enabled repositories over SSH. Existing clones and user code are never deleted."""

from __future__ import annotations

from tfc_asdev.catalog import Repo
from tfc_asdev.errors import FriendlyError
from tfc_asdev.plan import ApplyContext, Context, Op
from tfc_asdev.runner import clean_env

GIT_ENV = {
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new",
}


def op_id(repo: Repo) -> str:
    return f"repo:{repo.id}"


def clone_cmd(repo: Repo, target: str, platform: str | None) -> list[str]:
    cmd = ["git", "clone", "--progress", "--branch", repo.branch_for(platform)]
    if repo.submodules:
        cmd.append("--recurse-submodules")
    return cmd + [repo.url, target]


def plan(ctx: Context, earlier: list[Op]) -> list[Op]:
    ops = []
    deps = tuple(op.id for op in earlier if op.id == "folders")
    for repo in ctx.resolved.enabled_repos:
        target = ctx.resolved.repo_path(repo)
        if (target / ".git").exists():
            continue
        ops.append(Op(op_id(repo), "Workspace", repo.id,
                      f"{repo.folder} · {repo.branch_for(ctx.resolved.platform)}"
                      + (" · with submodules" if repo.submodules else ""),
                      "create", _clone_action(repo), deps))
    return ops


def _clone_action(repo: Repo):
    def action(a: ApplyContext) -> None:
        ctx = a.ctx
        target = ctx.resolved.repo_path(repo)
        if target.exists() and any(target.iterdir()):
            known = ctx.errors.match("already exists and is not an empty directory", repo=repo.folder)
            a.fail(known or FriendlyError("Folder is not empty", str(target)))
        target.parent.mkdir(parents=True, exist_ok=True)
        warnings: list[str] = []

        def on_line(line: str) -> None:
            a.output(line)
            if line.lower().startswith("warning:"):
                warnings.append(line.split(":", 1)[1].strip())

        cmd = clone_cmd(repo, str(target), ctx.resolved.platform)
        code = ctx.runner.stream(cmd, on_line, env=clean_env(GIT_ENV))
        if code != 0:
            a.fail(ctx.errors.describe(f"Clone {repo.id}", "\n".join(a.result.output), repo=repo.folder))
        ctx.state.section("repos")[repo.id] = str(target)
        if warnings:
            a.warn(warnings[0])

    return action
