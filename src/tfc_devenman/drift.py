"""What no longer matches the saved settings, e.g. changes made while the app was closed.

The planner already knows what would have to change; planned against the saved
settings, every task is something that diverged (or was never finished).
"""

from __future__ import annotations

from dataclasses import dataclass

from tfc_devenman.plan import Context, Op, build_plan


@dataclass(frozen=True)
class Drift:
    group: str             # Workspace | Docker | Shortcuts
    text: str              # short sentence for the user
    repo: str | None = None


def detect(ctx: Context) -> list[Drift]:
    return [describe(op, ctx) for op in build_plan(ctx)]


def describe(op: Op, ctx: Context) -> Drift:
    state = ctx.state
    if op.id == "folders":
        return Drift(op.group, f"Folders missing: {op.detail}")
    if op.id.startswith("repo:"):
        rid = op.id.split(":", 1)[1]
        if " holds " in op.detail:
            return Drift(op.group, f"{rid}: its folder holds another repository", rid)
        removed = rid in state.section("repos")
        return Drift(op.group, f"{rid} was removed" if removed else f"{rid} is not cloned", rid)
    if op.id == "docker:override":
        return Drift(op.group, "Container settings file is missing or was edited")
    if op.id == "docker:build":
        if op.title == "Rebuild image":
            return Drift(op.group, "Image build settings changed")
        built = state.section("container").get("image")
        return Drift(op.group, "Image was removed" if built else "Image is not built")
    if op.id == "docker:container":
        if op.title == "Create container":
            created = state.section("container").get("name")
            return Drift(op.group, "Container was removed" if created else "Container is not created")
        if "not created by" in op.detail:
            return Drift(op.group, "Container was replaced by one not created by the app")
        return Drift(op.group, "Container does not match the settings")
    if op.id == "shell:launcher":
        return Drift(op.group, "tfc command is still installed" if op.kind == "remove"
                     else "tfc command is missing or was changed")
    if op.id == "shell:bashrc":
        return Drift(op.group, "Aliases are still in ~/.bashrc" if op.kind == "remove"
                     else "Aliases in ~/.bashrc are missing or were changed")
    if op.id == "desktop:launcher":
        return Drift(op.group, "Desktop launcher is still there" if op.kind == "remove"
                     else "Desktop launcher is missing or was changed")
    return Drift(op.group, f"{op.title}: {op.detail}")


def summary(items: list[Drift], limit: int = 4) -> str:
    """One change as a sentence; several as one per line (at most `limit`, then 'and N more')."""
    texts = [d.text[0].upper() + d.text[1:] for d in items]
    if len(texts) > limit:
        texts = texts[:limit - 1] + [f"and {len(texts) - limit + 1} more"]
    return "\n".join(texts)


def full_list(items: list[Drift]) -> str:
    return "\n".join(d.text[0].upper() + d.text[1:] for d in items)
