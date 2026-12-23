import json

import pytest

from tfc_devenman import cli, enter
from tfc_devenman.errors import ErrorCatalog, TaskError
from tfc_devenman.modules import checks
from tfc_devenman.runner import FakeRunner, Result

from conftest import DESKTOP, make_ctx


def test_enter_targets(ctx):
    r = ctx.resolved
    assert enter.resolve_target(r, None) == "/workspace/autonomous-systems-vehicle"
    assert enter.resolve_target(r, "simulation") == "/workspace/autonomous-systems-simulation/ros2_ws"
    assert enter.resolve_target(r, "/data/rosbags/") == "/data/rosbags"
    with pytest.raises(TaskError) as exc:
        enter.resolve_target(r, "nope")
    assert "Unknown repository" in exc.value.error.title


def test_enter_unmounted_repo(paths, runner):
    ctx = make_ctx(paths, runner, {"container": {"default_enter": "/data", "mounts": [
        {"host": "${logs}", "container": "/data/logs"}]}})
    with pytest.raises(TaskError) as exc:
        enter.resolve_target(ctx.resolved, "vehicle")
    assert exc.value.error.title == "vehicle is not mounted"


def test_ensure_running():
    r = FakeRunner().on(["docker", "inspect"], Result(0, "running\n"))
    assert enter.ensure_running(r, "c") == []
    r = FakeRunner().on(["docker", "inspect"], Result(0, "exited\n"))
    assert enter.ensure_running(r, "c") == ["Started c."]
    assert ["docker", "start", "c"] in r.calls
    r = FakeRunner().on(["docker", "inspect"], Result(0, "restarting\n"))
    with pytest.raises(TaskError) as exc:
        enter.ensure_running(r, "c")
    assert exc.value.error.command == "tfc logs"
    r = FakeRunner().on(["docker", "inspect"], Result(1, "", "Error: No such object: c"))
    with pytest.raises(TaskError) as exc:
        enter.ensure_running(r, "c")
    assert exc.value.error.command == "tfc apply"


def test_x11_helpers():
    assert enter._display_number("localhost:10.0") == "10"
    assert enter._display_number(":0") == "0"
    assert enter.wildcard_entries("0100 0004 abcd 0001 30 0012 4d49\n") == "ffff 0004 abcd 0001 30 0012 4d49\n"
    args, warnings = enter.x11_args(FakeRunner(), "c", {}, 1000, 1)
    assert args == ["-e", "DISPLAY="] and warnings


def test_exec_command():
    assert enter.exec_command("c", "/workspace", ["-e", "DISPLAY=:0"]) == [
        "docker", "exec", "-it", "-w", "/workspace", "-e", "DISPLAY=:0", "c", "bash"]


def test_checks_report_fixes(ctx):
    r = FakeRunner()
    r.on(["docker", "info"], Result(1, "", "permission denied while trying to connect to the Docker daemon socket"))
    r.on(["git", "ls-remote"], Result(0, "abc refs/heads/main"))
    r.on(["git", "ls-remote", "--heads", "git@github.com:TecnicoFuelCell/autonomous-systems-io.git"],
         Result(128, "", "git@github.com: Permission denied (publickey)."))
    results = {c.id: c for c in checks.run_checks(r, ErrorCatalog.load(), DESKTOP, ctx.resolved.enabled_repos)}
    assert results["docker-permission"].status == "failed"
    assert results["docker-permission"].error.command == "sudo usermod -aG docker $USER"
    assert results["ssh"].status == "failed"
    assert "autonomous-systems-io" in results["ssh"].error.fix
    assert results["git"].status == "done"


def test_checks_all_good(ctx):
    r = FakeRunner()
    r.on(["docker", "info"], Result(0, '{"nvidia":{},"runc":{}}'))
    results = checks.run_checks(r, ErrorCatalog.load(), DESKTOP, ctx.resolved.enabled_repos)
    assert checks.blocking_failures(results) == []
    r.on(["docker", "info"], Result(0, '{"runc":{}}'))
    results = {c.id: c for c in checks.run_checks(r, ErrorCatalog.load(), DESKTOP, ctx.resolved.enabled_repos)}
    assert results["nvidia-toolkit"].status == "failed"


def test_cli_config_set_reset_export_import(home, tmp_path, capsys):
    base = ["--home", str(home), "config"]
    assert cli.main(base + ["set", "container.default_enter", "simulation"]) == 0
    saved = json.loads((home / ".config" / "tfc-devenman" / "config.json").read_text())
    assert saved == {"version": 1, "container": {"default_enter": "simulation"}}

    assert cli.main(base + ["set", "container.name", "TFC autonomous"]) == 2
    assert "lowercase" in capsys.readouterr().out

    out_file = tmp_path / "mine.tfc.json"
    assert cli.main(base + ["export", str(out_file)]) == 0
    assert cli.main(base + ["reset"]) == 0
    assert json.loads((home / ".config" / "tfc-devenman" / "config.json").read_text()) == {"version": 1}
    assert cli.main(base + ["import", str(out_file)]) == 0
    saved = json.loads((home / ".config" / "tfc-devenman" / "config.json").read_text())
    assert saved["container"]["default_enter"] == "simulation"


def test_detect_architecture(tmp_path):
    from tfc_devenman import platform
    r = FakeRunner().on(["nvidia-smi"], Result(0, "NVIDIA GH200 480GB\n"))
    tegra = tmp_path / "nv_tegra_release"
    info = platform.detect(r, machine="aarch64", tegra_release=tegra)
    assert (info.platform, info.jetson, info.gpu) == ("arm", False, "NVIDIA GH200 480GB")
    tegra.write_text("R38")
    info = platform.detect(r, machine="aarch64", tegra_release=tegra)
    assert (info.platform, info.jetson, info.label) == ("arm", True, "arm64 (Jetson)")
    info = platform.detect(FakeRunner(available=set()), machine="x86_64", tegra_release=tegra)
    assert (info.platform, info.gpu) == ("x86", None)
    assert platform.detect(r, machine="riscv64").platform is None


def test_arm_without_gpu_fails_the_check(ctx):
    from tfc_devenman.platform import PlatformInfo
    r = FakeRunner().on(["docker", "info"], Result(0, '{"nvidia":{}}'))
    results = {c.id: c for c in checks.run_checks(r, ErrorCatalog.load(), PlatformInfo("arm", "aarch64", None, "arm64"),
                                                  ctx.resolved.enabled_repos)}
    assert results["platform"].status == "failed"
    jetson = PlatformInfo("arm", "aarch64", None, "arm64 (Jetson)", jetson=True)
    results = {c.id: c for c in checks.run_checks(r, ErrorCatalog.load(), jetson, ctx.resolved.enabled_repos)}
    assert results["platform"].status == "done"


def test_container_status_ignores_other_objects_and_ownership(ctx):
    from tfc_devenman.modules import docker
    r = FakeRunner().on(["docker", "inspect", "--type", "container"], Result(0, "running\n"))
    ctx.runner = r
    assert docker.container_status(ctx) == "running"
    assert ["docker", "inspect", "--type", "container", "-f", "{{.State.Status}}", "tfc-autonomous"] in r.calls
    assert not docker.created_by_app(ctx)  # e.g. a container left over from the old jetson setup
    ctx.state.section("container").update({"name": "tfc-autonomous", "config_hash": "abc"})
    assert docker.created_by_app(ctx)


def test_list_branches_sorts_main_first():
    from tfc_devenman.modules import docker
    r = FakeRunner().on(["git", "ls-remote"], Result(0, "a\trefs/heads/feat/x\nb\trefs/heads/main\nc\trefs/heads/dev\n"))
    assert docker.list_branches(r, "git@github.com:T/x.git") == (["main", "dev", "feat/x"], "")
    r = FakeRunner().on(["git", "ls-remote"], Result(128, "", "Permission denied (publickey)"))
    branches, err = docker.list_branches(r, "git@github.com:T/x.git")
    assert branches == [] and "publickey" in err


def test_cli_parser_has_all_commands():
    parser = cli.build_parser()
    for cmd in ("enter", "up", "stop", "down", "build", "logs", "ps", "status", "doctor", "plan", "apply"):
        assert parser.parse_args([cmd]).command == cmd
    assert parser.parse_args(["enter", "simulation"]).target == "simulation"
