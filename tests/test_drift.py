"""Changes made outside the app are reported against the saved settings."""

import shutil

from tfc_devenman import drift
from tfc_devenman.modules import shell
from tfc_devenman.plan import Status, apply, build_plan
from tfc_devenman.runner import Result
from tfc_devenman.state import State

from conftest import add_compose_files, fake_clone, make_ctx


def applied(paths, runner):
    runner.on(["git", "clone"], fake_clone)
    runner.on(["docker", "compose"], Result(0))
    ctx = make_ctx(paths, runner)
    add_compose_files(ctx)
    assert all(r.status == Status.DONE for r in apply(build_plan(ctx), ctx))
    runner.on(["docker", "image", "inspect"], Result(0, "[]"))
    runner.on(["docker", "inspect"], Result(0, "running\n"))
    return make_ctx(paths, runner)


def test_nothing_changed_after_apply(paths, runner):
    assert drift.detect(applied(paths, runner)) == []


def test_removed_repo_container_image_and_aliases_are_reported(paths, runner):
    ctx = applied(paths, runner)
    shutil.rmtree(ctx.resolved.repo_path(ctx.resolved.repo("vehicle")))
    paths.bashrc.write_text(shell.strip_block(paths.bashrc.read_text()))
    runner.on(["docker", "inspect"], Result(1, "", "No such object"))
    runner.on(["docker", "image", "inspect"], Result(1, "", "No such image"))
    items = drift.detect(make_ctx(paths, runner))
    assert drift.Drift("Workspace", "vehicle was removed", "vehicle") in items
    texts = [d.text for d in items]
    assert "Image was removed" in texts and "Container was removed" in texts
    assert "Aliases in ~/.bashrc are missing or were changed" in texts
    lines = drift.summary(items, limit=2).splitlines()
    assert lines == ["Vehicle was removed", f"and {len(items) - 1} more"]
    assert len(drift.full_list(items).splitlines()) == len(items)


def test_a_repo_never_cloned_is_not_called_removed(paths, runner):
    ctx = applied(paths, runner)
    shutil.rmtree(ctx.resolved.repo_path(ctx.resolved.repo("io")))
    state = State.load(paths)
    state.section("repos").pop("io")
    state.save(paths)
    items = drift.detect(make_ctx(paths, runner))
    assert drift.Drift("Workspace", "io is not cloned", "io") in items
