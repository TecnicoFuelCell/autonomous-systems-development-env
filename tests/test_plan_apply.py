from tfc_devenman.plan import Status, apply, build_plan
from tfc_devenman.runner import Result

from conftest import add_compose_files, fake_clone, make_ctx


def ids(ops):
    return [op.id for op in ops]


def test_fresh_machine_plan(ctx):
    ops = build_plan(ctx)
    assert ids(ops) == [
        "folders",
        "repo:vehicle", "repo:core", "repo:io", "repo:simulation", "repo:docker",
        "docker:override", "docker:build", "docker:container",
        "shell:launcher", "shell:bashrc",
    ]
    assert [op.group for op in ops].count("Workspace") == 6
    build = next(op for op in ops if op.id == "docker:build")
    assert "repo:docker" in build.depends_on and "docker:override" in build.depends_on


def test_full_apply_then_nothing_left(ctx, runner, paths):
    runner.on(["git", "clone"], fake_clone)
    runner.on(["docker", "compose"], Result(0), ["#13 [9/14] RUN pip install torch", "done"])
    add_compose_files(ctx)
    steps = []

    class Listener:
        def on_start(self, op): pass
        def on_output(self, op, line): pass
        def on_progress(self, op, current, total, text): steps.append((current, total))
        def on_finish(self, result): pass

    results = apply(build_plan(ctx), ctx, Listener())
    assert all(r.status == Status.DONE for r in results), [(r.op.id, r.status, r.error) for r in results]
    assert (9, 14) in steps
    assert (paths.home / "tfc-autonomous" / "data" / "rosbags").is_dir()
    assert paths.compose_override.exists()
    assert (paths.bin_dir / "tfc").exists()
    assert "# >>> tfc-devenman >>>" in paths.bashrc.read_text()

    # Docker now reports the image and container; the saved hash matches.
    runner.on(["docker", "image", "inspect"], Result(0, "[]"))
    runner.on(["docker", "inspect"], Result(0, "running\n"))
    again = make_ctx(paths, runner)
    assert build_plan(again) == []


def test_failure_stops_and_blocks_dependents(ctx, runner, paths):
    runner.on(["git", "clone"], fake_clone)
    runner.on(["docker", "compose"], Result(1), [
        "#13 [9/14] RUN pip install torch",
        "#13 612.9 ERROR: Could not install packages due to an OSError: [Errno 28] No space left on device",
    ])
    add_compose_files(ctx)
    results = {r.op.id: r for r in apply(build_plan(ctx), ctx)}
    assert results["repo:vehicle"].status == Status.DONE
    build = results["docker:build"]
    assert build.status == Status.FAILED
    assert build.error.title == "No space left on device"
    assert results["docker:container"].status == Status.BLOCKED
    assert results["shell:launcher"].status == Status.WAITING
    # Finished work is recorded and kept.
    assert "vehicle" in ctx.state.section("repos")
    assert paths.state_file.exists()


def test_retry_only_plans_what_is_left(ctx, runner, paths):
    runner.on(["git", "clone"], fake_clone)
    runner.on(["docker", "compose"], Result(1), ["ERROR: No space left on device"])
    add_compose_files(ctx)
    apply(build_plan(ctx), ctx)
    retry = build_plan(make_ctx(paths, runner))
    assert ids(retry)[0] == "docker:build"
    assert "folders" not in ids(retry) and not any(i.startswith("repo:") for i in ids(retry))


def test_clone_failure_uses_friendly_message(ctx, runner):
    runner.on(["git", "clone"], Result(128), [
        "Cloning into 'autonomous-systems-vehicle'...",
        "git@github.com: Permission denied (publickey).",
        "fatal: Could not read from remote repository.",
    ])
    results = apply(build_plan(ctx), ctx)
    failed = next(r for r in results if r.status == Status.FAILED)
    assert failed.op.id == "repo:vehicle"
    assert failed.error.title == "No SSH access to autonomous-systems-vehicle"


def test_missing_compose_files_explain_the_fix(ctx, runner):
    runner.on(["git", "clone"], fake_clone)
    results = apply(build_plan(ctx), ctx)
    failed = next(r for r in results if r.status == Status.FAILED)
    assert failed.op.id == "docker:build"
    assert failed.error.title == "Docker repository is out of date"


def test_changed_mount_recreates_container(paths, runner):
    ctx = make_ctx(paths, runner)
    runner.on(["git", "clone"], fake_clone)
    runner.on(["docker", "compose"], Result(0))
    add_compose_files(ctx)
    apply(build_plan(ctx), ctx)
    runner.on(["docker", "image", "inspect"], Result(0, "[]"))
    runner.on(["docker", "inspect"], Result(0, "running\n"))
    changed = make_ctx(paths, runner, {"container": {"name": "tfc-autonomous", "mounts": [
        {"host": "${code}", "container": "/workspace"},
        {"host": "${logs}", "container": "/data/logs"},
    ]}})
    ops = build_plan(changed)
    assert ids(ops) == ["docker:override", "docker:container"]
    assert ops[1].kind == "recreate" and ops[1].destructive


def test_clone_into_non_empty_folder_is_refused(ctx, runner):
    target = ctx.resolved.repo_path(ctx.resolved.repo("vehicle"))
    target.mkdir(parents=True)
    (target / "notes.txt").write_text("mine")
    results = apply(build_plan(ctx), ctx)
    failed = next(r for r in results if r.status == Status.FAILED)
    assert failed.op.id == "repo:vehicle"
    assert failed.error.title == "Folder is not empty"
    assert (target / "notes.txt").read_text() == "mine"
    assert ["git", "clone"] not in [c[:2] for c in runner.calls]


def test_disabled_repo_is_not_cloned(paths, runner):
    ctx = make_ctx(paths, runner, {"repos": {"io": {"enabled": False}}})
    assert "repo:io" not in ids(build_plan(ctx))
