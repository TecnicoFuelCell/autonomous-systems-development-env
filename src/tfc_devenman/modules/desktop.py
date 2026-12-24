"""Desktop launcher that opens a terminal inside the container."""

from __future__ import annotations

import shlex
from pathlib import Path

from tfc_devenman.config import Resolved
from tfc_devenman.paths import read_text, write_text_atomic
from tfc_devenman.plan import ApplyContext, Context, Op

OP_ID = "desktop:launcher"


def file_name(resolved: Resolved) -> str:
    return f"{resolved.container_name}.desktop"


def launcher_name(resolved: Resolved) -> str:
    """The name in the app menu: desktop.name, or 'TFC <container>' when left empty."""
    return str(resolved.desktop.get("name") or "").strip() or f"TFC {resolved.container_name}"


def render(resolved: Resolved, tfc_command: list[str]) -> str:
    terminal = resolved.desktop.get("terminal", "auto")
    enter = shlex.join(tfc_command + ["enter"])
    if terminal == "auto":
        exec_line, use_terminal = enter, "true"
    else:
        exec_line, use_terminal = f"{terminal} -e {enter}", "false"
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        f"Name={launcher_name(resolved)}",
        f"Comment=Open a terminal in the {resolved.container_name} container",
        f"Exec={exec_line}",
        "Icon=utilities-terminal",
        f"Terminal={use_terminal}",
        "Categories=Development;",
        "X-TFC-Devenman=true",
        "",
    ])


def plan(ctx: Context, earlier: list[Op]) -> list[Op]:
    enabled = bool(ctx.resolved.desktop.get("enabled", False))
    on_desktop = bool(ctx.resolved.desktop.get("on_desktop", False))
    name = file_name(ctx.resolved)
    wanted: list[Path] = []
    if enabled:
        wanted.append(ctx.paths.applications_dir / name)
        if on_desktop:
            wanted.append(ctx.paths.desktop_dir / name)
    created = [Path(p) for p in ctx.state.section("desktop").get("files", [])]
    content = render(ctx.resolved, ctx.tfc_command)
    to_write = [p for p in wanted if read_text(p) != content]
    to_remove = [p for p in created if p not in wanted and p.exists()]
    if not to_write and not to_remove:
        return []

    def action(a: ApplyContext) -> None:
        for p in to_write:
            write_text_atomic(p, content, mode=0o755)
            a.ctx.state.add_to_list("desktop", "files", str(p))
            if p.parent == a.ctx.paths.desktop_dir and a.ctx.runner.which("gio"):
                a.ctx.runner.run(["gio", "set", str(p), "metadata::trusted", "true"], timeout=10)
            a.output(f"wrote {a.ctx.paths.short(p)}")
        for p in to_remove:
            p.unlink(missing_ok=True)
            a.ctx.state.remove_from_list("desktop", "files", str(p))
            a.output(f"removed {a.ctx.paths.short(p)}")

    if to_write:
        title, kind = "Desktop launcher", "create"
    else:
        title, kind = "Remove desktop launcher", "remove"
    detail = ", ".join(ctx.paths.short(p) for p in to_write + to_remove)
    return [Op(OP_ID, "Shortcuts", title, detail, kind, action)]
