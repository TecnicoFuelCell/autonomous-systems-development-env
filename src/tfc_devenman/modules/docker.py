"""Compose override, image build and the single container."""

from __future__ import annotations

from tfc_devenman import compose, nvidia
from tfc_devenman.errors import FriendlyError
from tfc_devenman.modules import repos as repos_module
from tfc_devenman.paths import read_text, write_text_atomic
from tfc_devenman.plan import ApplyContext, Context, Op

OVERRIDE_ID = "docker:override"
BUILD_ID = "docker:build"
CONTAINER_ID = "docker:container"


def image_exists(ctx: Context) -> bool:
    return ctx.runner.run(["docker", "image", "inspect", ctx.resolved.image], timeout=30).ok


def container_status(ctx: Context) -> str | None:
    """State of the container with our name (running, exited, ...), or None if there is none."""
    res = ctx.runner.run(["docker", "inspect", "--type", "container", "-f", "{{.State.Status}}",
                          ctx.resolved.container_name], timeout=30)
    return res.stdout.strip() if res.ok else None


def created_by_app(ctx: Context) -> bool:
    """True when tfc-devenman created the existing container (recorded in state.json)."""
    section = ctx.state.section("container")
    return bool(section.get("config_hash")) and section.get("name") == ctx.resolved.container_name


def list_branches(runner, url: str) -> tuple[list[str], str]:
    """Remote branch names via git ls-remote (works before cloning). Returns (branches, error output)."""
    from tfc_devenman.modules.repos import GIT_ENV
    from tfc_devenman.runner import clean_env

    res = runner.run(["git", "ls-remote", "--heads", url], env=clean_env(GIT_ENV), timeout=30)
    if not res.ok:
        return [], res.output
    names = []
    for line in res.stdout.splitlines():
        parts = line.split("\trefs/heads/", 1)
        if len(parts) == 2:
            names.append(parts[1].strip())
    return sorted(names, key=lambda b: (b not in ("main", "master"), b.lower())), ""


def plan(ctx: Context, earlier: list[Op]) -> list[Op]:
    resolved = ctx.resolved
    repo = resolved.docker_repo
    if repo is None or resolved.platform is None:
        return []
    ops: list[Op] = []
    repo_dep = tuple(op.id for op in earlier if op.id == repos_module.op_id(repo))
    text = compose.render_override(resolved)
    new_hash = compose.config_hash(text)

    if read_text(ctx.paths.compose_override) != text:
        def write_override(a: ApplyContext) -> None:
            write_text_atomic(a.ctx.paths.compose_override, text)
            a.ctx.state.section("docker")["override"] = str(a.ctx.paths.compose_override)
            a.output(f"wrote {a.ctx.paths.short(a.ctx.paths.compose_override)}")

        ops.append(Op(OVERRIDE_ID, "Docker", "Container settings",
                      ctx.paths.short(ctx.paths.compose_override), "modify", write_override))

    built_from = ctx.state.section("container").get("build_hash")
    stale = built_from is not None and built_from != compose.build_hash(resolved)
    build_needed = stale or not image_exists(ctx)
    if build_needed:
        title, detail = ("Rebuild image", f"{resolved.image} (build settings changed)") if stale \
            else ("Build image", resolved.image)
        ops.append(Op(BUILD_ID, "Docker", title, detail, "create", build_action,
                      repo_dep + tuple(o.id for o in ops)))

    status = container_status(ctx)
    recorded = ctx.state.section("container").get("config_hash")
    if status is None:
        ops.append(Op(CONTAINER_ID, "Docker", "Create container", resolved.container_name, "create",
                      _up_action(new_hash), repo_dep + tuple(o.id for o in ops)))
    elif recorded != new_hash or build_needed:
        why = "settings changed" if created_by_app(ctx) else "replaces a container not created by tfc-devenman"
        ops.append(Op(CONTAINER_ID, "Docker", "Recreate container",
                      f"{resolved.container_name} ({why})", "recreate",
                      _up_action(new_hash), repo_dep + tuple(o.id for o in ops), destructive=True))
    return ops


def check_compose_files(a: ApplyContext) -> None:
    missing = compose.missing_compose_files(a.ctx.resolved, a.ctx.paths)
    if missing:
        text = f"no compose.yaml in {missing[0].parent}"
        a.fail(a.ctx.errors.describe("Build image", text))


def require_gpu(a: ApplyContext) -> None:
    """The container needs the nvidia runtime; say so before a long build, not after it."""
    state = nvidia.status(a.ctx.runner)
    if state in (nvidia.NOT_CONFIGURED, nvidia.MISSING):
        a.fail(nvidia.error(state))


def run_build(ctx: Context, on_line, on_step=None) -> tuple[int, list[str]]:
    """Stream `docker compose build`; returns (exit code, output lines)."""
    lines: list[str] = []

    def handle(line: str) -> None:
        lines.append(line)
        on_line(line)
        step = compose.parse_step(line)
        if step and on_step:
            on_step(*step)

    cmd = compose.compose_cmd(ctx.resolved, ctx.paths, "build", "--progress=plain")
    return ctx.runner.stream(cmd, handle), lines


def build_action(a: ApplyContext) -> None:
    check_compose_files(a)
    require_gpu(a)
    code, lines = run_build(a.ctx, a.output, lambda k, m, text: a.progress(k, m, text))
    if code != 0:
        a.fail(a.ctx.errors.describe("Build image", "\n".join(lines)))
    section = a.ctx.state.section("container")
    section["image"] = a.ctx.resolved.image
    section["build_hash"] = compose.build_hash(a.ctx.resolved)


def _up_action(new_hash: str):
    def action(a: ApplyContext) -> None:
        check_compose_files(a)
        require_gpu(a)
        cmd = compose.compose_cmd(a.ctx.resolved, a.ctx.paths, "up", "-d", "--no-build")
        code = a.ctx.runner.stream(cmd, a.output)
        if code != 0:
            a.fail(a.ctx.errors.describe("Create container", "\n".join(a.result.output)))
        section = a.ctx.state.section("container")
        section["name"] = a.ctx.resolved.container_name
        section["config_hash"] = new_hash

    return action


def missing_override_error() -> FriendlyError:
    return FriendlyError("Container settings not written yet", "Run tfc apply first.", command="tfc apply")
