from tfc_devenman import compose, config as cfg
from tfc_devenman.catalog import effective_repos, load_catalog
from tfc_devenman.errors import ErrorCatalog


def test_catalog_overrides_and_extras():
    repos = effective_repos(load_catalog(), {
        "vehicle": {"branch": "feat/x"},
        "io": {"enabled": False},
        "extra": [{"id": "lanes", "url": "git@github.com:T/lanes.git", "branch": "master", "folder": "lanes"}],
    })
    by_id = {r.id: r for r in repos}
    assert by_id["vehicle"].branch == "feat/x"
    assert by_id["io"].enabled is False
    assert by_id["lanes"].extra and by_id["lanes"].name == "lanes"
    assert by_id["docker"].branch_for("arm") == "main"
    assert by_id["docker"].branch_for("x86") == "main"
    assert by_id["simulation"].workspace == "ros2_ws"


def test_known_errors_are_matched_with_values():
    errors = ErrorCatalog.load()
    err = errors.match("git@github.com: Permission denied (publickey).\nfatal: Could not read", repo="autonomous-systems-io")
    assert err.id == "ssh-publickey" and err.title == "No SSH access to autonomous-systems-io"
    assert err.help_url
    err = errors.match("ERROR: ... [Errno 28] No space left on device")
    assert err.title == "No space left on device"
    err = errors.match("permission denied while trying to connect to the Docker daemon socket")
    assert err.command == "sudo usermod -aG docker $USER"


def test_unknown_error_falls_back_to_last_error_line():
    err = ErrorCatalog.load().describe("Build image", "step 1\nstep 2\nERROR: something odd happened\ntrailing")
    assert err.title == "Build image failed"
    assert err.fix == "ERROR: something odd happened"


def test_override_has_resolved_values(home):
    resolved, _ = cfg.resolve(cfg.effective_config({"image": {"build_args": {"TORCH_CUDA": "cu130"}}}), home, "x86")
    text = compose.render_override(resolved)
    assert 'name: "tfc-autonomous"' in text
    assert "  tfc-autonomous:" in text
    assert 'image: "tfc-ros2-jazzy:x86"' in text
    assert 'target: "/workspace"' in text
    assert 'TORCH_CUDA: "cu130"' in text
    assert "${" not in text


def test_compose_command_passes_files_explicitly(home, paths):
    resolved, _ = cfg.resolve(cfg.effective_config({}), home, "arm")
    cmd = compose.compose_cmd(resolved, paths, "up", "-d")
    files = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-f"]
    assert files[0].endswith("compose.yaml") and "autonomous-systems-docker" in files[0]
    assert files[1].endswith("compose.arm.yaml")
    assert files[2] == str(paths.compose_override)
    assert cmd[:4] == ["docker", "compose", "-p", "tfc-autonomous"]
    assert cmd[-2:] == ["up", "-d"]


def test_parse_buildkit_steps():
    assert compose.parse_step("#13 [9/14] RUN python3 -m pip install torch") == (9, 14, "RUN python3 -m pip install torch")
    assert compose.parse_step("#7 [builder 3/5] RUN make") == (3, 5, "RUN make")
    assert compose.parse_step("#7 [tfc-autonomous base 3/5] RUN make") == (3, 5, "RUN make")
    assert compose.parse_step("Step 3/5 : RUN make") == (3, 5, "RUN make")
    assert compose.parse_step("#5 [tfc-autonomous internal] load build definition") is None
    assert compose.parse_step("#13 4.112 Looking in indexes") is None
