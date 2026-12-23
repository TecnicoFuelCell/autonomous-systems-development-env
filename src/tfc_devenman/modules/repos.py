"""Clone enabled repositories over SSH. Existing clones and user code are never deleted."""

from __future__ import annotations

from tfc_devenman.catalog import Repo
from tfc_devenman.errors import FriendlyError
from tfc_devenman.plan import ApplyContext, Context, Op
from tfc_devenman.runner import clean_env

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
    from tfc_devenman.clones import normalize_url, read_clone

    for repo in ctx.resolved.enabled_repos:
        target = ctx.resolved.repo_path(repo)
        if (target / ".git").exists():
            clone = read_clone(ctx.runner, target)
            if clone and clone.remote and normalize_url(clone.remote) != normalize_url(repo.url):
                ops.append(Op(op_id(repo), "Workspace", repo.id, f"{repo.folder} holds {clone.remote}", "create",
                              _conflict_action(repo, clone.remote), deps))
            continue
        ops.append(Op(op_id(repo), "Workspace", repo.id,
                      f"{repo.folder} · {repo.branch_for(ctx.resolved.platform)}"
                      + (" · with submodules" if repo.submodules else ""),
                      "create", _clone_action(repo), deps))
    return ops


def _conflict_action(repo: Repo, remote: str):
    def action(a: ApplyContext) -> None:
        a.fail(FriendlyError("Folder holds another repository",
                             f"{repo.folder} is a clone of {remote}. Choose another folder for {repo.id} "
                             "or move that clone away, then retry."))

    return action


def partial_path(target):
    """Hidden sibling a clone is written to before it is moved into place."""
    return target.parent / f".{target.name}.tfc-partial"


def _clone_action(repo: Repo):
    def action(a: ApplyContext) -> None:
        import shutil

        ctx = a.ctx
        target = ctx.resolved.repo_path(repo)
        if target.exists() and any(target.iterdir()):
            known = ctx.errors.match("already exists and is not an empty directory", repo=repo.folder)
            a.fail(known or FriendlyError("Folder is not empty", str(target)))
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = partial_path(target)
        shutil.rmtree(tmp, ignore_errors=True)
        warnings: list[str] = []

        def on_line(line: str) -> None:
            a.output(line)
            if line.lower().startswith("warning:"):
                warnings.append(line.split(":", 1)[1].strip())

        # Clone next to the target and move it into place only when complete, so an
        # interruption never leaves a half-cloned repository where tfc-devenman expects one.
        cmd = clone_cmd(repo, str(tmp), ctx.resolved.platform)
        code = ctx.runner.stream(cmd, on_line, env=clean_env(GIT_ENV))
        if code != 0 or not (tmp / ".git").exists():
            shutil.rmtree(tmp, ignore_errors=True)
            a.fail(ctx.errors.describe(f"Clone {repo.id}", "\n".join(a.result.output), repo=repo.folder))
        if target.exists():
            target.rmdir()  # empty, checked above
        tmp.rename(target)
        ctx.state.section("repos")[repo.id] = str(target)
        if warnings:
            a.warn(warnings[0])

    return action
