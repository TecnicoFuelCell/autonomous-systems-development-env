"""One apply at a time, and an interrupted apply leaves nothing half-done."""

from pathlib import Path

import pytest

from tfc_devenman import activity
from tfc_devenman.plan import ApplyBusy, Status, apply, build_plan, check_interrupted, recover_interrupted
from tfc_devenman.runlock import LockBusy, RunLock

from conftest import fake_clone, make_ctx


class PowerLoss(BaseException):
    """Stands in for the process dying: nothing in the engine catches it."""


def test_second_lock_is_refused(paths):
    with RunLock(paths):
        with pytest.raises(LockBusy):
            RunLock(paths).acquire("second")
    RunLock(paths).acquire("after release")


def test_a_lock_held_by_this_app_is_not_another_apply(paths, tmp_path):
    import subprocess
    import sys
    import time

    with RunLock(paths) as lock:
        assert lock.held_here() == "tfc-devenman" and RunLock(paths).held_elsewhere() is None
    assert RunLock(paths).held_here() is None

    script = tmp_path / "hold.py"
    script.write_text(
        "import sys, time\n"
        "from tfc_devenman.paths import AppPaths\n"
        "from tfc_devenman.runlock import RunLock\n"
        f"RunLock(AppPaths.for_user(r'{paths.home}')).acquire('tfc apply')\n"
        "print('held', flush=True)\n"
        "time.sleep(30)\n")
    other = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, text=True)
    try:
        assert other.stdout.readline().strip() == "held"
        assert RunLock(paths).held_elsewhere() is not None
    finally:
        other.kill()
        other.wait()
    time.sleep(0.2)
    assert RunLock(paths).held_elsewhere() is None


def test_apply_refuses_while_another_apply_runs(ctx):
    with RunLock(paths := ctx.paths):
        with pytest.raises(ApplyBusy) as exc:
            apply(build_plan(ctx), ctx)
        assert exc.value.error.title == "Another apply is running"
        assert check_interrupted(ctx)[1] is not None
    assert check_interrupted(make_ctx(paths, ctx.runner)) == (None, None)


def test_clone_goes_to_a_hidden_folder_and_is_moved_into_place(ctx, runner):
    targets = []

    def clone(cmd):
        targets.append(Path(cmd[-1]).name)
        return fake_clone(cmd)

    runner.on(["git", "clone"], clone)
    apply([op for op in build_plan(ctx) if op.id in ("folders", "repo:core")], ctx)
    assert targets == [".autonomous-systems-core.tfc-partial"]
    code = ctx.resolved.code_dir
    assert (code / "autonomous-systems-core" / ".git").is_dir()
    assert not list(code.glob(".*.tfc-partial"))


def test_interrupted_clone_is_cleaned_up_and_planned_again(paths, runner):
    ctx = make_ctx(paths, runner)

    def dies_mid_clone(cmd):
        if "autonomous-systems-io" in cmd[-1]:
            (Path(cmd[-1]) / ".git").mkdir(parents=True)
            raise PowerLoss()
        return fake_clone(cmd)

    runner.on(["git", "clone"], dies_mid_clone)
    with pytest.raises(PowerLoss):
        apply(build_plan(ctx), ctx)
    code = ctx.resolved.code_dir
    assert (code / ".autonomous-systems-io.tfc-partial").is_dir()
    assert not (code / "autonomous-systems-io").exists()
    assert activity.list_runs(paths)[0].status == "running"

    # Next start: the journal shows the run never finished.
    fresh = make_ctx(paths, runner)
    assert fresh.state.data["run"]["title"] == "io"
    recovery, owner = check_interrupted(fresh)
    assert owner is None and recovery.op_title == "io"
    assert not (code / ".autonomous-systems-io.tfc-partial").exists()
    assert "run" not in fresh.state.data
    run = activity.list_runs(paths)[0]
    assert run.status == "interrupted"
    io = next(t for t in run.tasks if t["id"] == "repo:io")
    assert io["status"] == "failed" and io["error"]["title"] == "Interrupted"
    assert next(t for t in run.tasks if t["id"] == "repo:core")["status"] == "done"

    # Retry: finished clones are kept, the interrupted one is cloned again.
    ops = [op.id for op in build_plan(make_ctx(paths, runner))]
    assert "repo:io" in ops and "repo:core" not in ops and "repo:vehicle" not in ops
    assert recover_interrupted(make_ctx(paths, runner)) is None


def test_finished_run_log_is_complete(ctx, runner, paths):
    runner.on(["git", "clone"], fake_clone)
    results = apply([op for op in build_plan(ctx) if op.id in ("folders", "repo:core")], ctx)
    assert all(r.status == Status.DONE for r in results)
    run = activity.list_runs(paths)[0]
    assert run.state == "finished" and run.status == "done" and run.counts == {"done": 2}
    assert "run" not in ctx.state.data
