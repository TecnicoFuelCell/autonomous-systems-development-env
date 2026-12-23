"""Docker must know the nvidia runtime; installing the toolkit alone is not enough."""

from tfc_devenman import nvidia
from tfc_devenman.errors import ErrorCatalog
from tfc_devenman.modules import checks, docker
from tfc_devenman.plan import Status, apply, build_plan
from tfc_devenman.runner import FakeRunner, Result

from conftest import DESKTOP, add_compose_files

RUNC_ONLY = '{"io.containerd.runc.v2":{"path":"runc"},"runc":{"path":"runc"}}'


def runner_with(runtimes: str, tools=("docker", "git", "nvidia-smi")) -> FakeRunner:
    r = FakeRunner(available=set(tools))
    r.on(["docker", "info"], Result(0, runtimes))
    return r


def test_status_reads_runtime_names_exactly():
    assert nvidia.status(runner_with('{"nvidia":{},"runc":{}}')) == nvidia.READY
    assert nvidia.status(runner_with('{"nvidia-cdi":{},"runc":{}}')) == nvidia.MISSING
    assert nvidia.status(runner_with(RUNC_ONLY, tools=("docker", "nvidia-ctk"))) == nvidia.NOT_CONFIGURED
    assert nvidia.status(runner_with("not json")) == nvidia.MISSING
    broken = FakeRunner().on(["docker", "info"], Result(1, "", "Cannot connect to the Docker daemon"))
    assert nvidia.status(broken) is None


def test_check_explains_and_offers_the_setup_when_the_toolkit_is_installed(ctx):
    r = runner_with(RUNC_ONLY, tools=("docker", "git", "nvidia-smi", "nvidia-ctk", "pkexec"))
    found = {c.id: c for c in checks.run_checks(r, ErrorCatalog.load(), DESKTOP, ctx.resolved.enabled_repos)}
    check = found["nvidia-toolkit"]
    assert check.status == "failed" and check.title == "Docker is not set up for NVIDIA GPUs"
    assert check.error.command == nvidia.SETUP_COMMAND and check.action == "nvidia-setup"

    r = runner_with(RUNC_ONLY, tools=("docker", "git", "nvidia-smi"))
    check = {c.id: c for c in checks.run_checks(r, ErrorCatalog.load(), DESKTOP, ctx.resolved.enabled_repos)}[
        "nvidia-toolkit"]
    assert check.title == "NVIDIA Container Toolkit missing" and check.action is None


def test_set_up_reports_a_closed_password_dialog_and_confirms_success():
    r = runner_with(RUNC_ONLY, tools=("docker", "nvidia-ctk", "pkexec"))
    r.on(["pkexec"], Result(126, "", "Error executing command as another user: Request dismissed"))
    err = nvidia.set_up(r)
    assert err.id == "nvidia-setup-cancelled" and err.command == nvidia.SETUP_COMMAND

    configured = {"done": False}

    def run_setup(cmd):
        configured["done"] = True
        return Result(0, "INFO Wrote updated config to /etc/docker/daemon.json")

    r.on(["pkexec"], run_setup)
    r.on(["docker", "info"], lambda cmd: Result(0, '{"nvidia":{},"runc":{}}' if configured["done"] else RUNC_ONLY))
    assert nvidia.set_up(r) is None
    assert ["pkexec", "sh", "-c", nvidia.CONFIGURE] in r.calls


def test_build_stops_before_building_when_docker_is_not_set_up(ctx, runner):
    runner.on(["docker", "info"], Result(0, RUNC_ONLY))
    runner.available.add("nvidia-ctk")
    add_compose_files(ctx)
    ops = [op for op in build_plan(ctx) if op.id in ("docker:override", docker.BUILD_ID)]
    results = {r.op.id: r for r in apply(ops, ctx)}
    build = results[docker.BUILD_ID]
    assert build.status == Status.FAILED and build.error.title == "Docker is not set up for NVIDIA GPUs"
    assert not [c for c in runner.calls if c[:2] == ["docker", "compose"] and "build" in c]


def test_docker_errors_point_to_the_setup_command():
    catalog = ErrorCatalog.load()
    for text in ("Error response from daemon: unknown or invalid runtime name: nvidia",
                 "docker: Error response from daemon: AMD CDI spec not found",
                 'could not select device driver "" with capabilities: [[gpu]]'):
        err = catalog.match(text)
        assert err and err.id == "nvidia-not-configured" and err.command == nvidia.SETUP_COMMAND
