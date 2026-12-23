"""Create the configured folder layout. Folders are never deleted (they hold user data)."""

from __future__ import annotations

from tfc_devenman.errors import FriendlyError
from tfc_devenman.plan import ApplyContext, Context, Op

OP_ID = "folders"


def plan(ctx: Context, earlier: list[Op]) -> list[Op]:
    missing = [p for p in ctx.resolved.layout.values() if not p.exists()]
    if not missing:
        return []
    names = ", ".join(ctx.paths.short(p) for p in missing)

    def action(a: ApplyContext) -> None:
        for path in missing:
            try:
                path.mkdir(parents=True, exist_ok=True)
            except PermissionError:
                a.fail(FriendlyError("Folder not writable", f"You cannot create {a.ctx.paths.short(path)}. "
                                     "Choose a folder in your home, then retry."))
            except FileExistsError:
                a.fail(FriendlyError("Path is a file", f"{a.ctx.paths.short(path)} exists but is not a folder."))
            a.ctx.state.add_to_list("folders", "created", str(path))
            a.output(f"created {a.ctx.paths.short(path)}")

    return [Op(OP_ID, "Workspace", "Folders", names, "create", action)]
