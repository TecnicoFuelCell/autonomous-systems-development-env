"""User configuration: recommended defaults + the user's changes, resolved and validated.

config.json stores only values that differ from data/defaults.json, so improved
recommendations reach everyone who never changed that value.
"""

from __future__ import annotations

import copy
import json
import os
import posixpath
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import Any

from tfc_devenman import __version__
from tfc_devenman.catalog import Repo, effective_repos, load_catalog
from tfc_devenman.paths import AppPaths, read_text, write_text_atomic

SCHEMA_VERSION = 1
PLATFORMS = ("x86", "arm")
LEGACY_PLATFORMS = {"desktop": "x86", "jetson": "arm"}  # names used before the single main branch
THEMES = ("light", "dark", "system")
TEXT_SCALES = (0.9, 1.0, 1.15, 1.3)

REF_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
REPO_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
FOLDER_RE = re.compile(r"^[A-Za-z0-9._-]+$")
ALIAS_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
CONTAINER_NAME_HINT = "Use lowercase letters, numbers, - or _"


class ConfigError(Exception):
    pass


@dataclass
class Issue:
    path: str
    message: str
    severity: str = "error"

    def __str__(self) -> str:
        return f"{self.path}: {self.message}"


@dataclass
class Mount:
    host: Path
    container: str
    read_only: bool = False


@dataclass
class Resolved:
    """Config with references and defaults resolved for one machine."""

    effective: dict[str, Any]
    home: Path
    platform: str | None
    layout: dict[str, Path]
    repos: list[Repo]
    image: str
    container_name: str
    mounts: list[Mount]
    default_enter: str
    shell: dict[str, Any] = field(default_factory=dict)
    desktop: dict[str, Any] = field(default_factory=dict)

    @property
    def enabled_repos(self) -> list[Repo]:
        return [r for r in self.repos if r.enabled]

    @property
    def code_dir(self) -> Path:
        return self.layout["code"]

    def repo(self, repo_id: str) -> Repo | None:
        return next((r for r in self.repos if r.id == repo_id), None)

    def repo_path(self, repo: Repo) -> Path:
        return self.code_dir / repo.folder

    @property
    def docker_repo(self) -> Repo | None:
        return next((r for r in self.enabled_repos if r.role == "docker"), None)

    @property
    def project(self) -> str:
        return self.container_name


# --------------------------------------------------------------------------
# Defaults, merging and minimal diffs
# --------------------------------------------------------------------------

def load_defaults() -> dict[str, Any]:
    text = resources.files("tfc_devenman").joinpath("data/defaults.json").read_text(encoding="utf-8")
    return json.loads(text)


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Dicts merge recursively; every other value (lists included) is replaced.

    A None value in the override removes the key (e.g. a recommended folder the
    user does not want).
    """
    out = copy.deepcopy(base)
    for key, value in override.items():
        if value is None:
            out.pop(key, None)
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def diff(effective: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    """The smallest override that turns defaults into effective (None marks a removed key)."""
    out: dict[str, Any] = {}
    for key, value in effective.items():
        if key not in defaults:
            out[key] = copy.deepcopy(value)
        elif isinstance(value, dict) and isinstance(defaults[key], dict):
            sub = diff(value, defaults[key])
            if sub:
                out[key] = sub
        elif value != defaults[key]:
            out[key] = copy.deepcopy(value)
    for key in defaults:
        if key not in effective and key != "version":
            out[key] = None
    return out


def effective_config(overrides: dict[str, Any], defaults: dict[str, Any] | None = None) -> dict[str, Any]:
    return deep_merge(defaults if defaults is not None else load_defaults(), overrides)


def is_customized(overrides: dict[str, Any], dotted: str) -> bool:
    node: Any = overrides
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


def reset_value(overrides: dict[str, Any], dotted: str) -> dict[str, Any]:
    """Remove one customized value so it follows the recommendation again."""
    out = copy.deepcopy(overrides)
    parts = dotted.split(".")
    node = out
    stack = []
    for part in parts[:-1]:
        if not isinstance(node.get(part), dict):
            return out
        stack.append((node, part))
        node = node[part]
    node.pop(parts[-1], None)
    for parent, key in reversed(stack):
        if not parent[key]:
            parent.pop(key)
    return out


# --------------------------------------------------------------------------
# Load / save
# --------------------------------------------------------------------------

def _load_json(path: Path) -> dict[str, Any] | None:
    text = read_text(path)
    if text is None:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path} is not valid JSON (line {exc.lineno}): {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a JSON object")
    return data


def load_overrides(paths: AppPaths, draft: bool = False) -> dict[str, Any] | None:
    """The user's saved changes, or None when there is no config yet."""
    data = _load_json(paths.draft_file if draft else paths.config_file)
    if data is None:
        return None
    data.pop("version", None)
    return data


def save_overrides(paths: AppPaths, effective: dict[str, Any], draft: bool = False) -> dict[str, Any]:
    overrides = diff(effective, load_defaults())
    overrides.pop("version", None)
    payload = {"version": SCHEMA_VERSION, **overrides}
    write_text_atomic(paths.draft_file if draft else paths.config_file,
                      json.dumps(payload, indent=2, sort_keys=False) + "\n")
    if not draft and paths.draft_file.exists():
        paths.draft_file.unlink()
    return overrides


# --------------------------------------------------------------------------
# Resolution
# --------------------------------------------------------------------------

def _expand_home(value: str, home: Path) -> str:
    if value == "~":
        return str(home)
    if value.startswith("~/"):
        return str(home / value[2:])
    return value


def _is_abs(value: str) -> bool:
    return value.startswith(("/", "\\")) or Path(value).is_absolute()


def resolve_layout(layout: dict[str, Any], home: Path) -> tuple[dict[str, Path], list[Issue]]:
    issues: list[Issue] = []
    raw = {k: v for k, v in layout.items() if isinstance(v, str)}
    for k, v in layout.items():
        if not isinstance(v, str):
            issues.append(Issue(f"layout.{k}", "Must be a folder path"))
    resolved: dict[str, Path] = {}
    failed_names: set[str] = set()

    def resolve_one(name: str, seen: tuple[str, ...]) -> Path | None:
        if name in resolved:
            return resolved[name]
        if name in failed_names:
            return None
        result = _resolve_uncached(name, seen)
        if result is None:
            failed_names.add(name)
        return result

    def _resolve_uncached(name: str, seen: tuple[str, ...]) -> Path | None:
        if name in seen:
            issues.append(Issue(f"layout.{name}", "Folders refer to each other in a loop: " + " -> ".join(seen + (name,))))
            return None
        value = raw[name]
        failed = False

        def repl(m: re.Match) -> str:
            nonlocal failed
            ref = m.group(1)
            if ref not in raw:
                issues.append(Issue(f"layout.{name}", f"Unknown folder ${{{ref}}}"))
                failed = True
                return m.group(0)
            target = resolve_one(ref, seen + (name,))
            if target is None:
                failed = True
                return m.group(0)
            return str(target)

        text = REF_RE.sub(repl, value)
        if failed:
            return None
        text = _expand_home(text, home)
        if not _is_abs(text):
            issues.append(Issue(f"layout.{name}", "Use a full path (starting with / or ~)"))
            return None
        resolved[name] = Path(os.path.normpath(text))
        return resolved[name]

    for name in raw:
        resolve_one(name, ())
    return resolved, issues


def resolve_value(value: str, layout: dict[str, Path], home: Path) -> str | None:
    """Replace ${name} with layout folders; None if a reference is unknown."""
    missing = False

    def repl(m: re.Match) -> str:
        nonlocal missing
        ref = m.group(1)
        if ref not in layout:
            missing = True
            return m.group(0)
        return str(layout[ref])

    text = REF_RE.sub(repl, value)
    if missing:
        return None
    return os.path.normpath(_expand_home(text, home))


def resolve(effective: dict[str, Any], home: Path, detected_platform: str | None,
            catalog: list[dict[str, Any]] | None = None) -> tuple[Resolved, list[Issue]]:
    issues: list[Issue] = []
    layout, layout_issues = resolve_layout(effective.get("layout", {}), home)
    issues += layout_issues
    for required in ("root", "code"):
        if required not in effective.get("layout", {}):
            issues.append(Issue(f"layout.{required}", "This folder is required"))
    if "code" not in layout:
        layout.setdefault("code", home / "tfc-autonomous" / "repositories")

    platform = LEGACY_PLATFORMS.get(effective.get("platform", "auto"), effective.get("platform", "auto"))
    if platform == "auto":
        platform = detected_platform

    repos = effective_repos(catalog if catalog is not None else load_catalog(), effective.get("repos", {}) or {})

    image_cfg = effective.get("image", {})
    tag = image_cfg.get("tag") or platform or "latest"
    image = f"{image_cfg.get('name', 'tfc-ros2-jazzy')}:{tag}"

    container = effective.get("container", {})
    mounts: list[Mount] = []
    for i, m in enumerate(container.get("mounts", [])):
        host_raw = m.get("host", "")
        host = resolve_value(host_raw, layout, home) if isinstance(host_raw, str) else None
        if host is None:
            ref = REF_RE.search(str(host_raw))
            name = ref.group(1) if ref else host_raw
            issues.append(Issue(f"container.mounts[{i}].host",
                                f"The folder {name} no longer exists. Choose another folder or remove this row."))
            continue
        mounts.append(Mount(Path(host), str(m.get("container", "")), bool(m.get("read_only", False))))

    resolved = Resolved(
        effective=effective,
        home=home,
        platform=platform,
        layout=layout,
        repos=repos,
        image=image,
        container_name=str(container.get("name", "")),
        mounts=mounts,
        default_enter=str(container.get("default_enter", "")),
        shell=dict(effective.get("shell", {})),
        desktop=dict(effective.get("desktop", {})),
    )
    return resolved, issues


# --------------------------------------------------------------------------
# Folder tree (layout entries written as ${parent}/name)
# --------------------------------------------------------------------------

FOLDER_INFO = {
    "root": "Everything tfc-devenman creates goes inside this folder.",
    "code": "Repositories are cloned here. Required.",
    "data": "Data shared with the container: logs, rosbags and more.",
    "logs": "Logs written by programs running in the container.",
    "rosbags": "Recorded rosbags.",
    "models": "Model weights (YOLO, depth models, ...).",
}
REQUIRED_FOLDERS = ("root", "code")
CHILD_RE = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}/(.+)$")


@dataclass
class FolderNode:
    key: str
    parent: str | None
    name: str
    depth: int


def folder_tree(layout: dict[str, Any]) -> list[FolderNode]:
    """Layout as a tree in display order (parents before children)."""
    parents: dict[str, str | None] = {}
    names: dict[str, str] = {}
    for key, value in layout.items():
        m = CHILD_RE.match(str(value))
        if m and m.group(1) in layout and m.group(1) != key:
            parents[key], names[key] = m.group(1), m.group(2)
        else:
            parents[key], names[key] = None, str(value)
    children: dict[str | None, list[str]] = {}
    for key in layout:
        children.setdefault(parents[key], []).append(key)
    out: list[FolderNode] = []
    seen: set[str] = set()

    def walk(parent: str | None, depth: int) -> None:
        for key in children.get(parent, []):
            if key in seen:
                continue
            seen.add(key)
            out.append(FolderNode(key, parent, names[key], depth))
            walk(key, depth + 1)

    walk(None, 0)
    for key in layout:  # anything left in a reference loop
        if key not in seen:
            out.append(FolderNode(key, None, names[key], 0))
    return out


def descendants(layout: dict[str, Any], key: str) -> list[str]:
    nodes = folder_tree(layout)
    found = {key}
    changed = True
    while changed:
        changed = False
        for n in nodes:
            if n.parent in found and n.key not in found:
                found.add(n.key)
                changed = True
    return [n.key for n in nodes if n.key in found]


def new_folder_key(layout: dict[str, Any], name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9_]", "_", name.strip()).strip("_").lower() or "folder"
    if base[0].isdigit():
        base = "f_" + base
    key, n = base, 2
    while key in layout:
        key, n = f"{base}_{n}", n + 1
    return key


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------

def container_path_for(resolved: Resolved, host: Path) -> str | None:
    """Where a host folder appears inside the container (longest mount wins)."""
    best: tuple[int, str] | None = None
    host_s = os.path.normpath(str(host))
    for m in resolved.mounts:
        root = os.path.normpath(str(m.host))
        if host_s == root or host_s.startswith(root.rstrip(os.sep) + os.sep):
            rel = os.path.relpath(host_s, root).replace(os.sep, "/")
            path = m.container if rel == "." else posixpath.join(m.container, rel)
            if best is None or len(root) > best[0]:
                best = (len(root), posixpath.normpath(path))
    return best[1] if best else None


def validate(resolved: Resolved, issues: list[Issue] | None = None) -> list[Issue]:
    out = list(issues or [])
    eff = resolved.effective

    ui = eff.get("ui", {})
    if ui.get("theme") not in THEMES:
        out.append(Issue("ui.theme", "Choose light, dark or system"))
    if ui.get("text_scale") not in TEXT_SCALES:
        out.append(Issue("ui.text_scale", "Choose 90%, 100%, 115% or 130%"))

    if eff.get("platform", "auto") not in ("auto",) + PLATFORMS + tuple(LEGACY_PLATFORMS):
        out.append(Issue("platform", "Choose auto, x86 or arm"))
    elif resolved.platform is None:
        out.append(Issue("platform", "Could not detect the architecture; choose x86 or arm", "warning"))

    if not NAME_RE.match(resolved.container_name):
        out.append(Issue("container.name", CONTAINER_NAME_HINT))

    image_name = eff.get("image", {}).get("name", "")
    if not re.match(r"^[a-z0-9][a-z0-9._/-]*$", str(image_name)):
        out.append(Issue("image.name", "Use lowercase letters, numbers, ., /, - or _"))

    seen_targets: dict[str, int] = {}
    for i, m in enumerate(resolved.mounts):
        if not m.container.startswith("/"):
            out.append(Issue(f"container.mounts[{i}].container", "Use a path starting with /"))
        elif m.container in seen_targets:
            other = resolved.mounts[seen_targets[m.container]]
            out.append(Issue(f"container.mounts[{i}].container",
                             f"{m.container} is already used by {other.host.name}"))
        else:
            seen_targets[m.container] = i
    if not any(m.container == "/workspace" for m in resolved.mounts):
        out.append(Issue("container.mounts", "Mount a folder at /workspace", "warning"))

    ids: set[str] = set()
    folders: set[str] = set()
    for repo in resolved.repos:
        prefix = f"repos.{repo.id}" if not repo.extra else f"repos.extra.{repo.id}"
        if not REPO_ID_RE.match(repo.id):
            out.append(Issue(prefix, "Repository names use lowercase letters, numbers, - or _"))
        if repo.id in ids:
            out.append(Issue(prefix, f"Another repository is already called {repo.id}"))
        ids.add(repo.id)
        if not repo.url:
            out.append(Issue(f"{prefix}.url", "Add the SSH clone URL"))
        if not FOLDER_RE.match(repo.folder or ""):
            out.append(Issue(f"{prefix}.folder", "Use a folder name without /"))
        elif repo.enabled and repo.folder in folders:
            out.append(Issue(f"{prefix}.folder", f"{repo.folder} is used by another repository"))
        folders.add(repo.folder)
        ws = posixpath.normpath(repo.workspace or ".")
        if ws.startswith("..") or ws.startswith("/"):
            out.append(Issue(f"{prefix}.workspace", "Use a folder inside the repository"))
    if resolved.docker_repo is None:
        out.append(Issue("repos", "Enable the Docker repository to build the image"))

    target = resolved.default_enter
    if target.startswith("/"):
        pass
    else:
        repo = resolved.repo(target)
        if repo is None or not repo.enabled:
            out.append(Issue("container.default_enter", f"{target or 'nothing'} is not an enabled repository"))
        elif container_path_for(resolved, resolved.repo_path(repo)) is None:
            out.append(Issue("container.default_enter", f"{repo.folder} is not inside any mounted folder"))

    for name in (resolved.shell.get("aliases") or {}):
        if not ALIAS_RE.match(name):
            out.append(Issue(f"shell.aliases.{name}", "Alias names use letters, numbers, - or _"))

    launcher = resolved.desktop.get("name") or ""
    if not isinstance(launcher, str) or any(ord(c) < 32 for c in launcher):
        out.append(Issue("desktop.name", "Use a name on one line"))
    elif len(launcher.strip()) > 60:
        out.append(Issue("desktop.name", "Use at most 60 characters"))
    return out


def errors_only(issues: list[Issue]) -> list[Issue]:
    return [i for i in issues if i.severity == "error"]


# --------------------------------------------------------------------------
# Import / export (.tfc.json)
# --------------------------------------------------------------------------

EXPORT_KIND = "tfc-devenman-config"


def _portable(value: Any, home: Path) -> Any:
    if isinstance(value, dict):
        return {k: _portable(v, home) for k, v in value.items()}
    if isinstance(value, list):
        return [_portable(v, home) for v in value]
    if isinstance(value, str):
        h = str(home)
        if value == h:
            return "~"
        if value.startswith(h + "/") or value.startswith(h + os.sep):
            return "~/" + value[len(h) + 1:].replace(os.sep, "/")
    return value


def export_config(overrides: dict[str, Any], home: Path, *, full: bool = False, machine: bool = False,
                  platform: str | None = None, hostname: str | None = None) -> dict[str, Any]:
    body = effective_config(overrides) if full else copy.deepcopy(overrides)
    body.pop("version", None)
    if not machine:
        body.pop("platform", None)
    return {
        "kind": EXPORT_KIND,
        "version": SCHEMA_VERSION,
        "app_version": __version__,
        "exported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": {"platform": platform, "hostname": hostname},
        "config": _portable(body, home),
    }


def import_config(data: Any) -> tuple[dict[str, Any], list[Issue]]:
    """Read an exported file into overrides. Never applies anything."""
    if not isinstance(data, dict) or data.get("kind") != EXPORT_KIND:
        return {}, [Issue("file", "This is not a tfc-devenman configuration file")]
    version = data.get("version")
    if not isinstance(version, int) or version > SCHEMA_VERSION:
        return {}, [Issue("file", "This file comes from a newer tfc-devenman; update the app first")]
    body = data.get("config")
    if not isinstance(body, dict):
        return {}, [Issue("file", "The file has no configuration")]
    overrides = diff(effective_config(body), load_defaults())
    overrides.pop("version", None)
    return overrides, []
