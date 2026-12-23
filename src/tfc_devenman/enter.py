"""tfc enter: open a shell in the container, in a repo's workspace, with X11 when available."""

from __future__ import annotations

import os
import posixpath

from tfc_devenman.config import Resolved, container_path_for
from tfc_devenman.errors import FriendlyError, TaskError
from tfc_devenman.runner import Runner


def resolve_target(resolved: Resolved, target: str | None) -> str:
    """Repo id or absolute container path -> container path."""
    name = target or resolved.default_enter
    if name.startswith("/"):
        return posixpath.normpath(name)
    repo = resolved.repo(name)
    if repo is None:
        known = ", ".join(r.id for r in resolved.enabled_repos)
        raise TaskError(FriendlyError(f"Unknown repository {name}", f"Use one of: {known}, or a path like /workspace."))
    host = resolved.repo_path(repo) / repo.workspace
    path = container_path_for(resolved, host)
    if path is None:
        raise TaskError(FriendlyError(f"{repo.id} is not mounted",
                                      f"{repo.folder} is not inside any folder mounted in the container. "
                                      "Add a mount in the app or with tfc config."))
    return path


def _display_number(display: str) -> str:
    num = display.rsplit(":", 1)[-1] if ":" in display else ""
    return num.split(".", 1)[0]


def x11_auth_entries(runner: Runner, display: str, xauthority: str) -> str:
    """Host X cookie entries for DISPLAY (works for local :0 and ssh -X localhost:10.0)."""
    if not runner.which("xauth") or not os.access(xauthority, os.R_OK):
        return ""
    res = runner.run(["xauth", "-f", xauthority, "nlist", display], timeout=10)
    entries = res.stdout.strip() if res.ok else ""
    num = _display_number(display)
    if not entries and num:
        numhex = num.encode().hex()
        needle = f" {len(num):04x} {numhex} 0012 "
        res = runner.run(["xauth", "-f", xauthority, "nlist"], timeout=10)
        if res.ok:
            entries = "\n".join(ln for ln in res.stdout.splitlines() if needle in ln)
    return entries


def wildcard_entries(entries: str) -> str:
    """Rewrite the address family to 'wildcard' (ffff) so the cookie matches inside the container."""
    return "\n".join("ffff" + ln[4:] for ln in entries.splitlines() if ln.strip()) + "\n"


def x11_args(runner: Runner, container: str, env: dict[str, str], uid: int, pid: int) -> tuple[list[str], list[str]]:
    """docker exec arguments for X11, plus warnings to print."""
    display = env.get("DISPLAY", "")
    if not display:
        return ["-e", "DISPLAY="], ["No DISPLAY: entering without GUI support (use ssh -X or the desktop terminal)."]
    args = ["-e", f"DISPLAY={display}", "-e", "QT_X11_NO_MITSHM=1"]
    xauthority = env.get("XAUTHORITY") or os.path.join(env.get("HOME", "~"), ".Xauthority")
    entries = x11_auth_entries(runner, display, xauthority)
    if not entries:
        return args, ["Could not read the X11 cookie; GUI apps work only if the X server allows it (xhost +local:)."]
    local = f"/tmp/.docker.xauth.{uid}"
    try:
        if os.path.exists(local):
            os.unlink(local)
        fd = os.open(local, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.close(fd)
    except OSError:
        return args, ["Could not write the X11 cookie file; GUI apps may not work."]
    merged = runner.run(["xauth", "-f", local, "nmerge", "-"], input=wildcard_entries(entries), timeout=10)
    remote = f"/tmp/.Xauthority.{pid}"
    copied = merged.ok and runner.run(["docker", "cp", local, f"{container}:{remote}"], timeout=30).ok
    if not copied:
        return args, ["Could not copy the X11 cookie into the container; GUI apps may not work."]
    return args + ["-e", f"XAUTHORITY={remote}"], []


def ensure_running(runner: Runner, container: str) -> list[str]:
    """Start a stopped container; raise with a clear message otherwise."""
    res = runner.run(["docker", "inspect", "--type", "container", "-f", "{{.State.Status}}", container], timeout=30)
    if not res.ok:
        if "permission denied" in res.output.lower():
            raise TaskError(FriendlyError("Docker permission", "Your user is not in the docker group. "
                                          "Run this, then log out and back in.",
                                          command="sudo usermod -aG docker $USER"))
        raise TaskError(FriendlyError(f"Container {container} does not exist", "Create it first.",
                                      command="tfc apply"))
    status = res.stdout.strip()
    if status == "running":
        return []
    if status == "restarting":
        raise TaskError(FriendlyError(f"Container {container} keeps restarting",
                                      "Check its logs for the reason.", command="tfc logs"))
    started = runner.run(["docker", "start", container], timeout=60)
    if not started.ok:
        raise TaskError(FriendlyError(f"Could not start {container}", started.output.strip() or "See docker logs."))
    return [f"Started {container}."]


def exec_command(container: str, workdir: str, x11: list[str], shell: str = "bash") -> list[str]:
    return ["docker", "exec", "-it", "-w", workdir, *x11, container, shell]
