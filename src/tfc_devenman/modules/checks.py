"""System check shown on the start screen and by `tfc doctor`."""

from __future__ import annotations

from dataclasses import dataclass

from tfc_devenman import nvidia
from tfc_devenman.catalog import Repo
from tfc_devenman.errors import ErrorCatalog, FriendlyError
from tfc_devenman.modules.repos import GIT_ENV
from tfc_devenman.platform import PlatformInfo
from tfc_devenman.runner import Runner, clean_env


@dataclass
class Check:
    id: str
    title: str
    status: str  # done | warning | failed
    error: FriendlyError | None = None
    blocking: bool = True
    action: str | None = None  # "nvidia-setup": the app can fix it (asks for the password)


def _fail(cid: str, title: str, error: FriendlyError, blocking: bool = True) -> Check:
    return Check(cid, title, "failed", error, blocking)


def run_checks(runner: Runner, errors: ErrorCatalog, platform: PlatformInfo, repos: list[Repo]) -> list[Check]:
    checks: list[Check] = []

    if platform.platform is None:
        checks.append(_fail("platform", "Architecture", FriendlyError(
            "Unsupported machine", f"Needs an x86_64 or arm64 machine with an NVIDIA GPU; this is {platform.arch}.")))
    elif platform.gpu is None and not platform.jetson:
        checks.append(_fail("platform", f"Architecture: {platform.label}", FriendlyError(
            "No NVIDIA GPU found", "nvidia-smi did not report a GPU. Install the NVIDIA driver, then check again.")))
    else:
        checks.append(Check("platform", f"Architecture: {platform.label}", "done"))

    if not runner.which("docker"):
        checks.append(_fail("docker", "Docker", FriendlyError(
            "Docker is not installed", "Install Docker Engine, then check again.",
            help_url="https://docs.docker.com/engine/install/ubuntu/")))
    else:
        info = nvidia.info(runner)
        if not info.ok:
            err = errors.describe("Docker", info.output)
            cid = "docker-permission" if err.id == "docker-permission" else "docker"
            title = "Docker permission" if cid == "docker-permission" else "Docker"
            checks.append(_fail(cid, title, err))
        else:
            checks.append(Check("docker", "Docker", "done"))
            state = nvidia.status(runner, info)
            if state == nvidia.READY:
                checks.append(Check("nvidia-toolkit", "NVIDIA Container Toolkit", "done"))
            else:
                err = nvidia.error(state)
                check = _fail("nvidia-toolkit", err.title, err)
                if state == nvidia.NOT_CONFIGURED and nvidia.can_set_up(runner):
                    check.action = "nvidia-setup"
                checks.append(check)

    if not runner.which("git"):
        checks.append(_fail("git", "git", FriendlyError("git is not installed", "Install git, then check again.",
                                                        command="sudo apt install git")))
    else:
        checks.append(Check("git", "git", "done"))
        checks.append(check_ssh(runner, errors, repos))
    return checks


def check_ssh(runner: Runner, errors: ErrorCatalog, repos: list[Repo]) -> Check:
    title = "SSH access to repositories"
    denied: list[str] = []
    other: FriendlyError | None = None
    for repo in repos:
        if not repo.enabled:
            continue
        res = runner.run(["git", "ls-remote", "--heads", repo.url], env=clean_env(GIT_ENV), timeout=30)
        if not res.ok:
            err = errors.describe(f"Access to {repo.folder}", res.output, repo=repo.folder)
            if err.id == "ssh-publickey":
                denied.append(repo.folder)
            elif other is None:
                other = err
    if denied:
        err = errors.match("Permission denied (publickey)", repo=", ".join(denied))
        assert err is not None
        err.fix = f"No access to {', '.join(denied)}. " + err.fix
        return _fail("ssh", title, err)
    if other:
        return _fail("ssh", title, other)
    return Check("ssh", title, "done")


def blocking_failures(checks: list[Check]) -> list[Check]:
    return [c for c in checks if c.status == "failed" and c.blocking]
