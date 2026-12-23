from tfc_devenman import clones
from tfc_devenman.plan import Status, apply, build_plan
from tfc_devenman.runner import FakeRunner, Result

from conftest import fake_clone, make_ctx


def fake_git_repo(path, remote, branch="main"):
    (path / ".git").mkdir(parents=True)
    return path, remote, branch


def runner_for(entries) -> FakeRunner:
    r = FakeRunner()
    r.on(["docker", "image", "inspect"], Result(1))
    r.on(["docker", "inspect"], Result(1))
    r.on(["git", "clone"], fake_clone)
    for path, remote, branch in entries:
        r.on(["git", "-C", str(path), "remote"], Result(0, remote + "\n"))
        r.on(["git", "-C", str(path), "rev-parse"], Result(0, branch + "\n"))
    return r


def test_normalize_url():
    for url in ("git@github.com:TecnicoFuelCell/Autonomous-Systems-Core.git",
                "https://github.com/TecnicoFuelCell/autonomous-systems-core",
                "ssh://git@github.com/TecnicoFuelCell/autonomous-systems-core.git/"):
        assert clones.normalize_url(url) == "github.com/tecnicofuelcell/autonomous-systems-core"


def test_scan_finds_clones_by_remote_even_under_other_names(paths):
    ctx = make_ctx(paths, FakeRunner())
    code = ctx.resolved.code_dir
    entries = [
        fake_git_repo(code / "autonomous-systems-vehicle", "git@github.com:TecnicoFuelCell/autonomous-systems-vehicle.git",
                      "feat/imu-usb-fallback"),
        fake_git_repo(code / "core", "https://github.com/TecnicoFuelCell/autonomous-systems-core"),
        fake_git_repo(code / "autonomous-systems-io", "git@github.com:someone/else.git"),
    ]
    found, conflicts = clones.scan(runner_for(entries), code, ctx.resolved.enabled_repos)
    assert found["vehicle"].clone.branch == "feat/imu-usb-fallback" and not found["vehicle"].folder_differs
    assert found["core"].folder_differs and found["core"].clone.path.name == "core"
    assert "io" in conflicts and conflicts["io"].clone.remote == "git@github.com:someone/else.git"
    assert "simulation" not in found and "simulation" not in conflicts


def test_existing_clone_is_not_cloned_again_and_conflicts_fail_clearly(paths):
    ctx = make_ctx(paths, FakeRunner())
    code = ctx.resolved.code_dir
    entries = [
        fake_git_repo(code / "autonomous-systems-vehicle", "git@github.com:TecnicoFuelCell/autonomous-systems-vehicle.git"),
        fake_git_repo(code / "autonomous-systems-io", "git@github.com:someone/else.git"),
    ]
    ctx = make_ctx(paths, runner_for(entries))
    ops = {op.id: op for op in build_plan(ctx)}
    assert "repo:vehicle" not in ops
    assert ops["repo:io"].detail == "autonomous-systems-io holds git@github.com:someone/else.git"
    results = {r.op.id: r for r in apply(list(ops.values()), ctx)}
    assert results["repo:io"].status == Status.FAILED
    assert results["repo:io"].error.title == "Folder holds another repository"
