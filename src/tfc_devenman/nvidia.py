"""Can Docker give containers the NVIDIA GPU? The container uses `runtime: nvidia`.

Installing the NVIDIA Container Toolkit is not enough: Docker only knows the
`nvidia` runtime after `nvidia-ctk runtime configure` registered it and Docker
restarted (JetPack does this on Jetson; on PCs it is a manual step).
"""

from __future__ import annotations

import json

from tfc_devenman.errors import FriendlyError
from tfc_devenman.runner import Result, Runner

READY = "ready"
NOT_CONFIGURED = "not-configured"  # toolkit installed, Docker not set up for it
MISSING = "missing"                # toolkit not installed

CONFIGURE = "nvidia-ctk runtime configure --runtime=docker && systemctl restart docker"
SETUP_COMMAND = "sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker"
INSTALL_URL = "https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html"
CONFIGURE_URL = INSTALL_URL + "#configuring-docker"


def docker_runtimes(text: str) -> set[str]:
    """Runtime names from `docker info --format '{{json .Runtimes}}'`."""
    try:
        data = json.loads(text)
    except ValueError:
        return set()
    return set(data) if isinstance(data, dict) else set()


def info(runner: Runner) -> Result:
    return runner.run(["docker", "info", "--format", "{{json .Runtimes}}"], timeout=30)


def status(runner: Runner, docker_info: Result | None = None) -> str | None:
    """READY / NOT_CONFIGURED / MISSING, or None when Docker itself did not answer."""
    docker_info = docker_info or info(runner)
    if not docker_info.ok:
        return None
    if "nvidia" in docker_runtimes(docker_info.stdout):
        return READY
    return NOT_CONFIGURED if runner.which("nvidia-ctk") else MISSING


def error(state: str) -> FriendlyError:
    if state == NOT_CONFIGURED:
        return FriendlyError("Docker is not set up for NVIDIA GPUs",
                             "The NVIDIA Container Toolkit is installed but Docker does not use it yet. "
                             "Set it up once, then retry.",
                             command=SETUP_COMMAND, help_url=CONFIGURE_URL, id="nvidia-not-configured")
    return FriendlyError("NVIDIA Container Toolkit missing",
                         "Install it and set up Docker for it, then retry.", help_url=INSTALL_URL, id="nvidia-missing")


def can_set_up(runner: Runner) -> bool:
    """The app can run the setup itself, asking for the admin password (pkexec)."""
    return bool(runner.which("pkexec") and runner.which("nvidia-ctk"))


def set_up(runner: Runner) -> FriendlyError | None:
    """Register the nvidia runtime and restart Docker via pkexec. None when it worked."""
    res = runner.run(["pkexec", "sh", "-c", CONFIGURE], timeout=300)
    if res.returncode in (126, 127):  # password dialog closed, or not authorized
        return FriendlyError("Docker was not set up", "The password was not entered. Try again, or run the command.",
                             command=SETUP_COMMAND, id="nvidia-setup-cancelled")
    if not res.ok:
        detail = (res.output.strip().splitlines() or ["unknown error"])[-1]
        return FriendlyError("Docker was not set up", detail, command=SETUP_COMMAND, id="nvidia-setup-failed")
    if status(runner) != READY:
        return FriendlyError("Docker is still not set up for NVIDIA GPUs",
                             "The setup ran but Docker does not list the nvidia runtime. Run the command and check "
                             "its output.", command=SETUP_COMMAND, id="nvidia-setup-failed")
    return None
