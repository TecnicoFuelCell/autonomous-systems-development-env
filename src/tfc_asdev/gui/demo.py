"""Demo mode: a simulated machine so the whole flow can be tried anywhere.

`tfc-asdev --demo` uses a throwaway home folder and this runner instead of real
docker/git. `--demo-fail build` (or clone, ssh, docker) shows the error states.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Sequence

from tfc_asdev.platform import PlatformInfo
from tfc_asdev.runner import Result, Runner

DEMO_PLATFORM = PlatformInfo("desktop", "x86_64", "NVIDIA GeForce RTX 3060", "Desktop (x86_64)")

BUILD_STEPS = [
    "FROM docker.io/library/ubuntu:24.04",
    "WORKDIR /workspace",
    "RUN apt-get update && apt-get install -y --no-install-recommends bash-completion bluez ...",
    "RUN curl -sSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key ...",
    "RUN apt-get update && apt-get install -y --no-install-recommends nvpl libcudss0-cuda-13 ...",
    "RUN python3 -m pip install --ignore-installed \"numpy==1.26.4\" casadi onnx onnxslim pandas ...",
    "RUN python3 -m pip install --no-deps bezier==2024.6.20",
    "RUN apt-get install -y python3-libnvinfer=10.16.1.11-1+cuda13.2",
    "RUN python3 -m pip install --pre torch torchvision --index-url https://download.pytorch.org/whl/cu130",
    "RUN python3 -m pip install --no-deps ultralytics ultralytics-thop",
    "RUN git clone https://github.com/DepthAnything/Video-Depth-Anything /tmp/vda ...",
    "RUN apt-get update && apt-get install -y --no-install-recommends python3-colcon-common-extensions ...",
    "RUN (rosdep init || true) && rosdep update",
    "COPY .bashrc.example /etc/tfc/ros2.bashrc",
]


class DemoRunner(Runner):
    def __init__(self, fail: str | None = None, speed: float = 1.0):
        self.fail = fail
        self.speed = speed
        self.image_built = False
        self.container_up = False
        self.cancelled = False

    def _sleep(self, seconds: float) -> None:
        time.sleep(seconds / self.speed)

    def which(self, name: str) -> str | None:
        return f"/usr/bin/{name}"

    def exec(self, cmd, env=None) -> None:
        pass

    def run(self, cmd: Sequence[str], *, cwd=None, env=None, timeout=60, input=None) -> Result:
        c = list(cmd)
        self._sleep(0.05)
        if c[:2] == ["docker", "info"]:
            if self.fail == "docker":
                return Result(1, "", "permission denied while trying to connect to the Docker daemon socket")
            return Result(0, '{"nvidia":{},"runc":{}}')
        if c[:2] == ["git", "ls-remote"]:
            self._sleep(0.15)
            if self.fail == "ssh" and c[-1].endswith("autonomous-systems-io.git"):
                return Result(128, "", "git@github.com: Permission denied (publickey).")
            return Result(0, "abc123\trefs/heads/main")
        if c[:3] == ["docker", "image", "inspect"]:
            return Result(0 if self.image_built else 1, "[]" if self.image_built else "", "" if self.image_built else "No such image")
        if c[:2] == ["docker", "inspect"]:
            return Result(0, "running\n") if self.container_up else Result(1, "", "No such object")
        if c[:2] == ["docker", "start"]:
            self.container_up = True
            return Result(0)
        if c[:1] == ["nvidia-smi"]:
            return Result(0, DEMO_PLATFORM.gpu)
        if c[:2] == ["git", "-C"]:
            if "rev-parse" in c:
                return Result(0, "main\n")
            return Result(0, "")
        return Result(0)

    def stream(self, cmd, on_line, *, cwd=None, env=None) -> int:
        c = list(cmd)
        if c[:2] == ["git", "clone"]:
            return self._clone(c, on_line)
        if c[:2] == ["docker", "compose"] and "build" in c:
            return self._build(on_line)
        if c[:2] == ["docker", "compose"] and "up" in c:
            for line in ("Network host  Created", "Container tfc-autonomous  Creating", "Container tfc-autonomous  Started"):
                self._sleep(0.3)
                on_line(line)
            self.container_up = True
            return 0
        if c[:2] == ["docker", "compose"] and ("stop" in c or "down" in c):
            self._sleep(0.5)
            on_line("Container tfc-autonomous  Stopped")
            self.container_up = False
            return 0
        on_line(" ".join(c))
        return 0

    def _clone(self, c: list[str], on_line) -> int:
        target = Path(c[-1])
        name = target.name
        on_line(f"Cloning into '{name}'...")
        for pct in (12, 47, 83, 100):
            if self.cancelled:
                return 130
            self._sleep(0.15)
            on_line(f"Receiving objects: {pct}% ({pct * 9}/{900})")
        if self.fail == "clone" and name == "autonomous-systems-io":
            on_line("git@github.com: Permission denied (publickey).")
            on_line("fatal: Could not read from remote repository.")
            return 128
        (target / ".git").mkdir(parents=True, exist_ok=True)
        if name == "autonomous-systems-docker":
            for f in ("compose.yaml", "compose.desktop.yaml", "compose.jetson.yaml"):
                (target / f).write_text("services: {}\n")
        if "--recurse-submodules" in c:
            if name == "autonomous-systems-simulation":
                on_line("warning: duplicate submodule entry for ros2_ws/src/core")
            on_line("Submodule 'core' registered for path 'core'")
        return 0

    def _build(self, on_line) -> int:
        n = len(BUILD_STEPS)
        on_line('#0 building with "default" instance using docker driver')
        for i, step in enumerate(BUILD_STEPS, start=1):
            if self.cancelled:
                on_line("ERROR: canceled")
                return 130
            num = i + 3
            on_line(f"#{num} [{i}/{n}] {step}")
            self._sleep(0.25)
            if i <= 5:
                on_line(f"#{num} CACHED")
                continue
            for k in range(3):
                if self.cancelled:
                    on_line("ERROR: canceled")
                    return 130
                self._sleep(0.2)
                on_line(f"#{num} {12.3 * (k + 1):.3f} working ({k + 1}/3)")
            if self.fail == "build" and i == 9:
                on_line(f"#{num} 612.9 ERROR: Could not install packages due to an OSError: [Errno 28] No space left on device")
                on_line(f"ERROR: failed to solve: process \"/bin/sh -c {step[4:60]}\" did not complete successfully: exit code: 1")
                return 1
            on_line(f"#{num} DONE {3.1 * i:.1f}s")
        on_line("#20 exporting to image")
        on_line("#20 naming to docker.io/library/tfc-ros2-jazzy:desktop done")
        self.image_built = True
        return 0
