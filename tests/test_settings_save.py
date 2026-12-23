"""Settings changes always become a task: saving them, and rebuilding when build settings change."""

import json

from tfc_devenman import config as cfg
from tfc_devenman.modules import settings
from tfc_devenman.plan import Status, apply, build_plan
from tfc_devenman.runner import Result

from conftest import add_compose_files, fake_clone, make_ctx


def test_labels_and_description_say_what_changes():
    effective = cfg.effective_config({"container": {"default_enter": "simulation"},
                                      "repos": {"vehicle": {"workspace": "ros2_ws_other"}}})
    keys = ["container.default_enter", "repos.vehicle.workspace", "shell.aliases.tfcs"]
    assert settings.label("repos.vehicle.branch") == "vehicle branch"
    assert settings.label("layout.rosbags") == "rosbags folder"
    assert settings.describe(keys, effective) == \
        "tfc enter default: simulation · vehicle ROS workspace: ros2_ws_other · aliases"
    assert settings.describe([], effective) == "recommended settings"


def test_save_task_writes_the_settings(paths, ctx):
    effective = cfg.effective_config({"container": {"default_enter": "simulation"}})
    op = settings.save_op(paths, effective, ["container.default_enter"])
    results = apply([op], ctx)
    assert results[0].status == Status.DONE
    assert json.loads(paths.config_file.read_text())["container"]["default_enter"] == "simulation"


def test_changed_build_args_rebuild_the_image(paths, runner):
    runner.on(["git", "clone"], fake_clone)
    runner.on(["docker", "compose"], Result(0))
    ctx = make_ctx(paths, runner)
    add_compose_files(ctx)
    assert all(r.status == Status.DONE for r in apply(build_plan(ctx), ctx))
    runner.on(["docker", "image", "inspect"], Result(0, "[]"))
    runner.on(["docker", "inspect"], Result(0, "running\n"))
    assert build_plan(make_ctx(paths, runner)) == []

    changed = make_ctx(paths, runner, {"image": {"build_args": {"TORCH_CUDA": "cu126"}}})
    ops = {op.id: op for op in build_plan(changed)}
    assert ops["docker:build"].title == "Rebuild image" and "build settings changed" in ops["docker:build"].detail
    assert "docker:container" in ops
