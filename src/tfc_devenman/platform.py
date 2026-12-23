"""Detect the CPU architecture (x86 or arm) of a machine with an NVIDIA GPU."""

from __future__ import annotations

import platform as _platform
from dataclasses import dataclass
from pathlib import Path

from tfc_devenman.runner import Runner

X86 = "x86"
ARM = "arm"
TEGRA_RELEASE = Path("/etc/nv_tegra_release")


@dataclass
class PlatformInfo:
    platform: str | None   # x86 | arm | None (unsupported)
    arch: str              # x86_64 | aarch64 | ...
    gpu: str | None
    label: str
    jetson: bool = False


def _gpu_name(runner: Runner) -> str | None:
    if not runner.which("nvidia-smi"):
        return None
    res = runner.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], timeout=15)
    if res.ok and res.stdout.strip():
        return res.stdout.strip().splitlines()[0]
    return None


def detect(runner: Runner, machine: str | None = None, tegra_release: Path = TEGRA_RELEASE) -> PlatformInfo:
    arch = (machine or _platform.machine()).lower()
    if arch in ("aarch64", "arm64"):
        if tegra_release.exists():
            return PlatformInfo(ARM, "aarch64", _gpu_name(runner) or "NVIDIA Jetson", "arm64 (Jetson)", jetson=True)
        return PlatformInfo(ARM, "aarch64", _gpu_name(runner), "arm64 (aarch64)")
    if arch in ("x86_64", "amd64"):
        return PlatformInfo(X86, "x86_64", _gpu_name(runner), "x86 (x86_64)")
    return PlatformInfo(None, arch, None, f"Unsupported ({arch})")
