"""Detect whether this machine is a Jetson or an x86_64 desktop with an NVIDIA GPU."""

from __future__ import annotations

import platform as _platform
from dataclasses import dataclass
from pathlib import Path

from tfc_asdev.runner import Runner

JETSON = "jetson"
DESKTOP = "desktop"
TEGRA_RELEASE = Path("/etc/nv_tegra_release")


@dataclass
class PlatformInfo:
    platform: str | None
    arch: str
    gpu: str | None
    label: str


def detect(runner: Runner, machine: str | None = None, tegra_release: Path = TEGRA_RELEASE) -> PlatformInfo:
    arch = (machine or _platform.machine()).lower()
    if arch in ("aarch64", "arm64") and tegra_release.exists():
        return PlatformInfo(JETSON, "aarch64", "NVIDIA Jetson", "Jetson (aarch64)")
    if arch in ("x86_64", "amd64"):
        gpu = None
        if runner.which("nvidia-smi"):
            res = runner.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], timeout=15)
            if res.ok and res.stdout.strip():
                gpu = res.stdout.strip().splitlines()[0]
        return PlatformInfo(DESKTOP, "x86_64", gpu, "Desktop (x86_64)")
    return PlatformInfo(None, arch, None, f"Unsupported ({arch})")
