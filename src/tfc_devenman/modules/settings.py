"""Saving the settings is the first task of an apply in the app.

Some settings change nothing on the computer until they are used (the default
repository for `tfc enter`, a repository's ROS workspace, the branch of a repository
that is already cloned): for those, saving is the whole apply.
"""

from __future__ import annotations

from typing import Any

from tfc_devenman import config as cfg
from tfc_devenman.paths import AppPaths
from tfc_devenman.plan import ApplyContext, Op

OP_ID = "settings:save"
GROUP = "Settings"

LABELS = {
    "platform": "platform",
    "container.default_enter": "tfc enter default",
    "container.name": "container name",
    "container.mounts": "folder mounts",
    "image.name": "image name",
    "image.tag": "image tag",
    "image.build_args": "build arguments",
    "shell.enabled": "terminal shortcuts",
    "shell.aliases": "aliases",
    "desktop.enabled": "desktop launcher",
    "desktop.name": "launcher name",
    "desktop.terminal": "terminal app",
    "desktop.on_desktop": "launcher on the desktop",
}
REPO_FIELDS = {"workspace": "ROS workspace", "url": "URL", "folder": "folder", "branch": "branch",
               "branches": "branch", "enabled": "on/off", "submodules": "submodules"}


def label(key: str) -> str:
    """'repos.vehicle.workspace' -> 'vehicle ROS workspace'."""
    parts = key.split(".")
    if parts[0] == "repos" and len(parts) >= 2:
        field = REPO_FIELDS.get(parts[2], parts[2].replace("_", " ")) if len(parts) > 2 else "settings"
        return f"{parts[1]} {field}"
    if parts[0] == "layout" and len(parts) >= 2:
        return f"{parts[1]} folder"
    for prefix, text in LABELS.items():
        if key == prefix or key.startswith(prefix + "."):
            return text
    return parts[-1].replace("_", " ")


def describe(keys: list[str], effective: dict[str, Any]) -> str:
    """Short list of what changes, with the new value for simple settings."""
    seen: dict[str, str] = {}
    for key in keys:
        name = label(key)
        if name in seen:
            continue
        value = _get(effective, key)
        simple = isinstance(value, (str, int, float, bool)) and len(str(value)) <= 32
        if isinstance(value, bool):
            value = "on" if value else "off"
        seen[name] = f"{name}: {value}" if simple and value != "" else name
    return " · ".join(seen.values()) or "recommended settings"


def _get(data: dict, dotted: str):
    node: Any = data
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def save_op(paths: AppPaths, effective: dict[str, Any], keys: list[str]) -> Op:
    def action(a: ApplyContext) -> None:
        cfg.save_overrides(paths, effective)
        a.output(f"saved {paths.short(paths.config_file)}")

    return Op(OP_ID, GROUP, "Save settings", describe(keys, effective), "modify", action)
