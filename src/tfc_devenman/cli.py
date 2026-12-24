"""tfc: command line for the TFC autonomous-systems development environment."""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from pathlib import Path
from typing import Sequence

from tfc_devenman import APP_NAME, __version__, activity, app, compose, config as cfg
from tfc_devenman import enter as enter_mod
from tfc_devenman import install as install_mod
from tfc_devenman import update as update_mod
from tfc_devenman.errors import FriendlyError, TaskError
from tfc_devenman.modules import checks as checks_mod
from tfc_devenman.modules import docker as docker_mod
from tfc_devenman.paths import AppPaths
from tfc_devenman.plan import ApplyBusy, Op, OpResult, Status, apply, build_plan, check_interrupted
from tfc_devenman.runlock import LockBusy, RunLock

ICONS = {"done": "✓", "warning": "⚠", "failed": "✕", "blocked": "⊝", "waiting": "○", "running": "◌", "info": "ℹ"}
COLORS = {"done": "32", "warning": "33", "failed": "31", "blocked": "90", "waiting": "90", "running": "34", "info": "34"}


class Out:
    def __init__(self, stream=None):
        self.stream = stream or sys.stdout
        self.color = hasattr(self.stream, "isatty") and self.stream.isatty() and "NO_COLOR" not in os.environ

    def _c(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.color else text

    def line(self, text: str = "") -> None:
        print(text, file=self.stream, flush=True)

    def status(self, status: str, text: str, indent: int = 0) -> None:
        icon = self._c(COLORS.get(status, "0"), ICONS.get(status, " "))
        self.line(" " * indent + f"{icon} {text}")

    def dim(self, text: str, indent: int = 2) -> None:
        self.line(" " * indent + self._c("90", text))

    def bold(self, text: str) -> None:
        self.line(self._c("1", text))

    def error(self, err: FriendlyError, prefix: str = "") -> None:
        self.status("failed", f"{prefix}{err.title}")
        for ln in err.lines():
            self.line(f"  {ln}")


def _fmt_duration(seconds: float) -> str:
    m, s = divmod(int(round(seconds)), 60)
    return f"{m}:{s:02d}"


class CliListener:
    def __init__(self, out: Out, verbose: bool = False):
        self.out = out
        self.verbose = verbose
        self.last_step: tuple[int, int] | None = None

    def on_start(self, op: Op) -> None:
        self.last_step = None
        self.out.status("running", f"{op.group} · {op.title}")

    def on_output(self, op: Op, line: str) -> None:
        if self.verbose:
            self.out.dim(line, 4)

    def on_progress(self, op: Op, current: int, total: int, text: str) -> None:
        if (current, total) != self.last_step:
            self.last_step = (current, total)
            self.out.dim(f"step {current} of {total} · {text[:100]}", 4)

    def on_finish(self, result: OpResult) -> None:
        op = result.op
        name = f"{op.group} · {op.title}"
        if result.status == Status.DONE:
            self.out.status("done", f"{name} ({_fmt_duration(result.duration)})")
        elif result.status == Status.WARNING:
            self.out.status("warning", f"{name}: {result.warning}")
        elif result.status == Status.FAILED and result.error:
            self.out.error(result.error, f"{op.title} failed: ")
            if result.output and not self.verbose:
                self.out.dim("last output:", 2)
                for ln in result.output[-8:]:
                    self.out.dim(ln, 4)
        elif result.status == Status.BLOCKED:
            self.out.status("blocked", f"{name} (blocked)")


# --------------------------------------------------------------------------

def _load(args, out: Out, require_valid: bool = True) -> app.Loaded:
    paths = AppPaths.for_user(args.home) if getattr(args, "home", None) else AppPaths.for_user()
    try:
        loaded = app.load(paths)
    except cfg.ConfigError as exc:
        out.error(FriendlyError("Configuration file is broken", str(exc)))
        raise SystemExit(2)
    if require_valid and loaded.errors_in_config:
        out.status("failed", "The configuration has problems:")
        for issue in loaded.errors_in_config:
            out.line(f"  {issue.path}: {issue.message}")
        out.line(f"  Fix them in the app or in {paths.short(paths.config_file)}.")
        raise SystemExit(2)
    return loaded


def print_plan(out: Out, ops: list[Op]) -> None:
    if not ops:
        out.status("done", "Everything matches your settings. Nothing to do.")
        return
    group = None
    for op in ops:
        if op.group != group:
            group = op.group
            out.bold(group)
        mark = "!" if op.destructive else " "
        out.line(f" {mark} {op.title:<22} {op.detail}")


def cmd_plan(args, out: Out) -> int:
    loaded = _load(args, out)
    print_plan(out, build_plan(loaded.ctx))
    return 0


def report_interrupted(ctx, out: Out) -> bool:
    """Clean up after an interrupted run. False if another apply is running now."""
    recovery, owner = check_interrupted(ctx)
    if owner:
        out.error(ApplyBusy(owner).error)
        return False
    if recovery:
        where = f" during \"{recovery.op_title}\"" if recovery.op_title else ""
        out.status("warning", f"The last apply was interrupted{where}. Unfinished work was removed; "
                              "the remaining changes are applied again.")
    return True


def cmd_apply(args, out: Out) -> int:
    loaded = _load(args, out)
    if not report_interrupted(loaded.ctx, out):
        return 1
    if not loaded.has_config:
        out.status("info", "No saved settings yet: using the recommended settings.")
    ops = build_plan(loaded.ctx)
    print_plan(out, ops)
    if not ops:
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            out.line("Run with --yes to apply without asking.")
            return 2
        answer = input(f"Apply {len(ops)} change(s)? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            return 1
    if not loaded.has_config:
        cfg.save_overrides(loaded.ctx.paths, loaded.ctx.resolved.effective)
    out.line()
    try:
        results = apply(ops, loaded.ctx, CliListener(out, args.verbose))
    except ApplyBusy as busy:
        out.error(busy.error)
        return 1
    log = activity.list_runs(loaded.ctx.paths, 1)
    if log:
        out.dim(f"Log: {loaded.ctx.paths.short(log[0].path)}", 0)
    failed = [r for r in results if r.status == Status.FAILED]
    out.line()
    if failed:
        out.status("failed", "Setup stopped. Finished tasks are kept. Fix the problem, then run: tfc apply")
        return 1
    out.status("done", "All changes applied.")
    return 0


def cmd_doctor(args, out: Out) -> int:
    loaded = _load(args, out, require_valid=False)
    ctx = loaded.ctx
    results = checks_mod.run_checks(ctx.runner, ctx.errors, ctx.platform, ctx.resolved.enabled_repos)
    for c in results:
        if c.status == "done":
            out.status("done", c.title)
        else:
            out.status(c.status, c.title)
            if c.error:
                out.line(f"  {c.error.title}")
                for ln in c.error.lines():
                    out.line(f"  {ln}")
    for issue in loaded.issues:
        out.status("failed" if issue.severity == "error" else "warning", f"Settings · {issue.path}: {issue.message}")
    failures = checks_mod.blocking_failures(results)
    if failures:
        out.line()
        out.line(f"Fix the {len(failures)} failed check(s), then run: tfc doctor")
        return 1
    return 0


def _require_override(loaded: app.Loaded, out: Out) -> bool:
    paths = loaded.ctx.paths
    if not paths.compose_override.exists():
        out.error(docker_mod.missing_override_error())
        return False
    missing = compose.missing_compose_files(loaded.ctx.resolved, paths)
    if missing:
        out.error(loaded.ctx.errors.describe("docker compose", f"no compose.yaml in {missing[0].parent}"))
        return False
    return True


def _locked(fn):
    """Run a command that changes the image or container under the run lock."""
    def wrapper(args, out: Out, *rest) -> int:
        home = getattr(args, "home", None)
        lock = RunLock(AppPaths.for_user(home) if home else AppPaths.for_user())
        try:
            lock.acquire(f"tfc {args.command}")
        except LockBusy as busy:
            out.error(ApplyBusy(busy.owner).error)
            return 1
        try:
            return fn(args, out, *rest)
        finally:
            lock.release()
    return wrapper


@_locked
def cmd_build(args, out: Out) -> int:
    loaded = _load(args, out)
    if not _require_override(loaded, out):
        return 1
    last: list[tuple[int, int]] = []

    def on_step(k: int, m: int, text: str) -> None:
        if not last or last[-1] != (k, m):
            last.append((k, m))
            out.status("running", f"step {k} of {m} · {text[:100]}")

    code, lines = docker_mod.run_build(loaded.ctx, (lambda ln: out.dim(ln, 4)) if args.verbose else (lambda ln: None),
                                       on_step)
    if code != 0:
        err = loaded.ctx.errors.describe("Build image", "\n".join(lines))
        out.error(err, "Build image failed: ")
        for ln in lines[-8:]:
            out.dim(ln, 4)
        return 1
    out.status("done", f"Built {loaded.ctx.resolved.image}")
    return 0


def _compose_passthrough(args, out: Out, *compose_args: str) -> int:
    loaded = _load(args, out)
    if not _require_override(loaded, out):
        return 1
    cmd = compose.compose_cmd(loaded.ctx.resolved, loaded.ctx.paths, *compose_args)
    lines: list[str] = []

    def on_line(line: str) -> None:
        lines.append(line)
        out.line(line)

    code = loaded.ctx.runner.stream(cmd, on_line)
    if code != 0:
        out.error(loaded.ctx.errors.describe(f"docker compose {compose_args[0]}", "\n".join(lines)))
        return 1
    return 0


def cmd_enter(args, out: Out) -> int:
    loaded = _load(args, out)
    ctx = loaded.ctx
    try:
        workdir = enter_mod.resolve_target(ctx.resolved, args.target)
        for msg in enter_mod.ensure_running(ctx.runner, ctx.resolved.container_name):
            out.status("info", msg)
        env = dict(os.environ)
        x11, warnings = enter_mod.x11_args(ctx.runner, ctx.resolved.container_name, env,
                                           os.getuid() if hasattr(os, "getuid") else 0, os.getpid())
    except TaskError as exc:
        out.error(exc.error)
        return 1
    for w in warnings:
        out.status("warning", w)
    ctx.runner.exec(enter_mod.exec_command(ctx.resolved.container_name, workdir, x11))
    return 0


def cmd_status(args, out: Out) -> int:
    loaded = _load(args, out, require_valid=False)
    ctx = loaded.ctx
    r = ctx.resolved
    status = docker_mod.container_status(ctx)
    out.bold("Container")
    out.status("done" if status == "running" else ("waiting" if status else "failed"),
               f"{r.container_name}: {status or 'not created'}")
    out.status("done" if docker_mod.image_exists(ctx) else "waiting", f"image {r.image}")
    out.bold("Repositories")
    for repo in r.enabled_repos:
        path = r.repo_path(repo)
        if not (path / ".git").exists():
            out.status("waiting", f"{repo.id:<12} not cloned")
            continue
        res = ctx.runner.run(["git", "-C", str(path), "rev-parse", "--abbrev-ref", "HEAD"], timeout=10)
        branch = res.stdout.strip() if res.ok else "?"
        dirty = ctx.runner.run(["git", "-C", str(path), "status", "--porcelain"], timeout=10)
        mark = " · uncommitted changes" if dirty.ok and dirty.stdout.strip() else ""
        out.status("done", f"{repo.id:<12} {branch}{mark}")
    return 0


# --------------------------------------------------------------------------
# tfc config
# --------------------------------------------------------------------------

def _parse_value(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def _set_dotted(data: dict, dotted: str, value) -> dict:
    out = json.loads(json.dumps(data))
    node = out
    parts = dotted.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
        if not isinstance(node, dict):
            raise ValueError(f"{part} is not a section")
    node[parts[-1]] = value
    return out


def _save_checked(loaded: app.Loaded, overrides: dict, out: Out) -> int:
    paths = loaded.ctx.paths
    effective = cfg.effective_config(overrides)
    resolved, issues = cfg.resolve(effective, paths.home, loaded.ctx.platform.platform)
    problems = cfg.errors_only(cfg.validate(resolved, issues))
    if problems:
        out.status("failed", "Not saved:")
        for issue in problems:
            out.line(f"  {issue.path}: {issue.message}")
        return 2
    cfg.save_overrides(paths, effective)
    out.status("done", "Saved. Run tfc apply to make the changes.")
    return 0


def cmd_config(args, out: Out) -> int:
    paths = AppPaths.for_user(args.home) if args.home else AppPaths.for_user()
    action = args.action
    if action == "path":
        out.line(str(paths.config_file))
        return 0
    loaded = _load(args, out, require_valid=False)
    if action == "show":
        data = loaded.ctx.resolved.effective if args.full else {"version": cfg.SCHEMA_VERSION, **loaded.overrides}
        out.line(json.dumps(data, indent=2))
        return 0
    if action == "set":
        try:
            overrides = _set_dotted(loaded.overrides, args.key, _parse_value(args.value))
        except ValueError as exc:
            out.status("failed", str(exc))
            return 2
        overrides = cfg.diff(cfg.effective_config(overrides), cfg.load_defaults())
        return _save_checked(loaded, overrides, out)
    if action == "reset":
        overrides = cfg.reset_value(loaded.overrides, args.key) if args.key else {}
        return _save_checked(loaded, overrides, out)
    if action == "export":
        data = cfg.export_config(loaded.overrides, paths.home, full=args.full, machine=args.machine,
                                 platform=loaded.ctx.platform.platform, hostname=socket.gethostname())
        Path(args.file).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        out.status("done", f"Exported to {args.file}")
        return 0
    if action == "import":
        try:
            data = json.loads(Path(args.file).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            out.error(FriendlyError("Could not read the file", str(exc)))
            return 2
        overrides, issues = cfg.import_config(data)
        if issues:
            for issue in issues:
                out.status("failed", issue.message)
            return 2
        return _save_checked(loaded, overrides, out)
    return 2


def _paths(args) -> AppPaths:
    return AppPaths.for_user(args.home) if getattr(args, "home", None) else AppPaths.for_user()


def cmd_install_app(args, out: Out) -> int:
    paths = _paths(args)
    try:
        done = install_mod.install(paths)
    except install_mod.InstallError as exc:
        out.error(FriendlyError(exc.title, exc.fix))
        return 1
    out.status("done", f"Installed tfc-devenman {done.version} in {paths.short(done.path)}")
    for title in install_mod.refresh_launchers(paths):
        out.status("done", f"Updated {title}")
    if str(paths.bin_dir) not in os.environ.get("PATH", "").split(os.pathsep):
        out.status("info", f"Open a new terminal (or add {paths.short(paths.bin_dir)} to PATH) to use tfc-devenman.")
    out.line(f"Open it from the app menu: {APP_NAME}.")
    return 0


def cmd_uninstall_app(args, out: Out) -> int:
    paths = _paths(args)
    if not args.yes:
        if not sys.stdin.isatty():
            out.line("Run with --yes to uninstall without asking.")
            return 2
        out.line("Removes the app, its menu entry and the shortcuts that run it.")
        out.line("Your settings, repositories, image and container stay.")
        if input("Uninstall tfc-devenman? [y/N] ").strip().lower() not in ("y", "yes"):
            return 1
    try:
        removed = install_mod.uninstall(paths)
    except install_mod.InstallError as exc:
        out.error(FriendlyError(exc.title, exc.fix))
        return 1
    for item in removed:
        out.status("done", f"Removed {item}")
    out.status("done", "tfc-devenman is uninstalled.")
    return 0


def cmd_update(args, out: Out) -> int:
    paths = _paths(args)
    try:
        release = update_mod.check(paths, force=True)
    except update_mod.UpdateError as exc:
        out.error(FriendlyError(exc.title, exc.fix))
        return 1
    if release is None:
        out.status("done", f"tfc-devenman {__version__} is the latest version.")
        return 0
    out.status("info", f"Version {release.version} is available (you have {__version__}): {release.page}")
    if args.check:
        return 0
    if not install_mod.frozen():
        out.line("  Running from source: update with git pull.")
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            out.line("Run with --yes to update without asking.")
            return 2
        if input(f"Download and install {release.version}? [y/N] ").strip().lower() not in ("y", "yes"):
            return 1
    shown = {"pct": -10}

    def progress(done: int, total: int) -> None:
        pct = done * 100 // total if total else 0
        if pct >= shown["pct"] + 10:
            shown["pct"] = pct
            out.dim(f"downloading {pct}%", 2)

    try:
        done = update_mod.install_release(paths, release, progress)
    except update_mod.UpdateError as exc:
        out.error(FriendlyError(exc.title, exc.fix))
        return 1
    install_mod.refresh_launchers(paths)
    out.status("done", f"Installed tfc-devenman {done.version}. Restart the app to use it.")
    return 0


# --------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tfc", description="TFC autonomous-systems development environment.")
    p.add_argument("--home", help=argparse.SUPPRESS)
    p.add_argument("--version", action="version", version=f"tfc {__version__}")
    sub = p.add_subparsers(dest="command", metavar="<command>")

    e = sub.add_parser("enter", help="open a shell in the container (repo name, path, or the default)")
    e.add_argument("target", nargs="?", help="repository name (vehicle, simulation, ...) or a container path")
    sub.add_parser("up", help="start the container")
    sub.add_parser("stop", help="stop the container (kept, restartable)")
    sub.add_parser("down", help="stop and remove the container")
    b = sub.add_parser("build", help="build the image")
    b.add_argument("-v", "--verbose", action="store_true", help="show the full build output")
    lg = sub.add_parser("logs", help="show container logs")
    lg.add_argument("--no-follow", action="store_true")
    sub.add_parser("ps", help="show the container")
    sub.add_parser("status", help="container, image and repositories at a glance")
    sub.add_parser("doctor", help="check Docker, the NVIDIA toolkit, git and SSH access")
    sub.add_parser("plan", help="show what apply would change")
    a = sub.add_parser("apply", help="make this computer match your settings")
    a.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    a.add_argument("-v", "--verbose", action="store_true", help="show command output")

    c = sub.add_parser("config", help="show or change settings")
    csub = c.add_subparsers(dest="action", metavar="<action>", required=True)
    csub.add_parser("path", help="print the config file path")
    cs = csub.add_parser("show", help="print your settings")
    cs.add_argument("--full", action="store_true", help="include recommended values")
    cset = csub.add_parser("set", help="change one value, e.g. container.default_enter simulation")
    cset.add_argument("key")
    cset.add_argument("value")
    cr = csub.add_parser("reset", help="return a value (or everything) to the recommendation")
    cr.add_argument("key", nargs="?")
    ce = csub.add_parser("export", help="write your settings to a .tfc.json file")
    ce.add_argument("file")
    ce.add_argument("--full", action="store_true", help="include recommended values")
    ce.add_argument("--machine", action="store_true", help="include machine-specific values")
    ci = csub.add_parser("import", help="read settings from a .tfc.json file")
    ci.add_argument("file")

    up = sub.add_parser("update", help="check for a newer tfc-devenman and install it")
    up.add_argument("--check", action="store_true", help="only tell whether a newer version exists")
    up.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    sub.add_parser("install-app", help="install this downloaded app for your user (app menu, ~/.local/bin)")
    u = sub.add_parser("uninstall-app", help="remove the app and its shortcuts (settings and repositories stay)")
    u.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    out = Out()
    handlers = {
        "enter": cmd_enter,
        "build": cmd_build,
        "status": cmd_status,
        "doctor": cmd_doctor,
        "plan": cmd_plan,
        "apply": cmd_apply,
        "config": cmd_config,
        "update": cmd_update,
        "install-app": cmd_install_app,
        "uninstall-app": cmd_uninstall_app,
        "up": _locked(lambda a, o: _compose_passthrough(a, o, "up", "-d", "--no-build")),
        "stop": _locked(lambda a, o: _compose_passthrough(a, o, "stop")),
        "down": _locked(lambda a, o: _compose_passthrough(a, o, "down")),
        "ps": lambda a, o: _compose_passthrough(a, o, "ps"),
        "logs": lambda a, o: _compose_passthrough(a, o, "logs", *([] if a.no_follow else ["-f"])),
    }
    if not args.command:
        parser.print_help()
        return 0
    try:
        return handlers[args.command](args, out)
    except KeyboardInterrupt:
        out.line()
        out.status("warning", "Interrupted.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
