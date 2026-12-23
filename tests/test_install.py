"""Installing the downloaded app for the user, and removing it again."""

import sys

import pytest

from tfc_devenman import config as cfg, entry, install
from tfc_devenman.modules import shell
from tfc_devenman.runlock import RunLock
from tfc_devenman.state import State

from conftest import DESKTOP


def make_bundle(tmp_path, name="bundle", marker="one"):
    b = tmp_path / name
    (b / "_internal").mkdir(parents=True)
    (b / install.EXECUTABLE).write_text("#!/bin/sh\n")
    (b / "_internal" / "marker").write_text(marker)
    return b


@pytest.fixture
def frozen_at(monkeypatch):
    def at(executable):
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "executable", str(executable))
    return at


def test_install_writes_the_version_script_menu_entry_and_state(paths, tmp_path):
    done = install.install(paths, make_bundle(tmp_path), "0.1.0")
    target = paths.install_dir / "versions" / "0.1.0"
    assert done.path == target and (target / install.EXECUTABLE).exists()
    assert str(target / install.EXECUTABLE) in install.app_script(paths).read_text()
    entry_text = install.desktop_entry(paths).read_text()
    assert f"Exec={install.app_script(paths)}" in entry_text
    assert install.icon_file(paths).read_bytes()[:4] == b"\x89PNG"
    assert install.installed_version(paths) == "0.1.0"


def test_new_versions_keep_the_previous_one_and_replace_in_place(paths, tmp_path):
    versions = paths.install_dir / "versions"
    install.install(paths, make_bundle(tmp_path, "a"), "0.1.0")
    install.install(paths, make_bundle(tmp_path, "b"), "0.2.0")
    assert sorted(p.name for p in versions.iterdir()) == ["0.1.0", "0.2.0"]
    install.install(paths, make_bundle(tmp_path, "c"), "0.3.0")
    assert sorted(p.name for p in versions.iterdir()) == ["0.2.0", "0.3.0"]
    install.install(paths, make_bundle(tmp_path, "d", marker="two"), "0.3.0")
    assert (versions / "0.3.0" / "_internal" / "marker").read_text() == "two"
    assert not [p for p in versions.iterdir() if p.name.startswith(".")]


def test_install_refuses_non_bundles_and_waits_for_a_running_apply(paths, tmp_path):
    with pytest.raises(install.InstallError, match="not a tfc-devenman download"):
        install.install(paths, tmp_path, "0.1.0")
    with pytest.raises(install.InstallError, match="Only the downloaded app"):
        install.install(paths)
    with RunLock(paths):
        with pytest.raises(install.InstallError, match="Another apply is running"):
            install.install(paths, make_bundle(tmp_path), "0.1.0")


def test_tfc_command_follows_the_install(paths, tmp_path, frozen_at):
    assert install.tfc_command(paths)[1:] == ["-m", "tfc_devenman"]  # developer install
    bundle = make_bundle(tmp_path)
    frozen_at(bundle / install.EXECUTABLE)
    assert install.tfc_command(paths) == [str(bundle / install.EXECUTABLE), "cli"]
    assert install.offer(paths) == "install"
    install.install(paths)
    assert install.tfc_command(paths) == [str(install.app_script(paths)), "cli"]
    assert install.offer(paths) is None  # this version is installed
    frozen_at(paths.install_dir / "versions" / install.__version__ / install.EXECUTABLE)
    assert install.running_installed(paths) and install.offer(paths) is None


def test_an_older_installed_version_offers_an_update(paths, tmp_path, frozen_at):
    install.install(paths, make_bundle(tmp_path, "old"), "0.0.1")
    frozen_at(make_bundle(tmp_path) / install.EXECUTABLE)
    assert install.offer(paths) == "update"


def test_refresh_points_the_tfc_launcher_at_the_installed_app(paths, tmp_path, runner, frozen_at):
    cfg.save_overrides(paths, cfg.effective_config({}))
    frozen_at(make_bundle(tmp_path) / install.EXECUTABLE)
    install.install(paths)
    refreshed = install.refresh_launchers(paths, runner, DESKTOP)
    assert "tfc command" in refreshed
    assert str(install.app_script(paths)) in (paths.bin_dir / "tfc").read_text()


def test_uninstall_removes_the_app_and_its_shortcuts_but_keeps_settings(paths, tmp_path):
    cfg.save_overrides(paths, cfg.effective_config({}))
    install.install(paths, make_bundle(tmp_path), "0.1.0")
    launcher = paths.bin_dir / "tfc"
    launcher.write_text(shell.launcher_text([str(install.app_script(paths)), "cli"]))
    paths.bashrc.write_text("export A=1\n" + shell.render_block(cfg.resolve(cfg.effective_config({}), paths.home,
                                                                          "x86")[0]))
    desktop_file = paths.applications_dir / "tfc-autonomous.desktop"
    desktop_file.write_text("[Desktop Entry]\n")
    state = State.load(paths)
    state.section("shell").update({"launcher": str(launcher), "bashrc_block": True})
    state.section("desktop")["files"] = [str(desktop_file)]
    state.save(paths)

    removed = install.uninstall(paths)
    assert not launcher.exists() and not desktop_file.exists()
    assert not install.app_script(paths).exists() and not install.desktop_entry(paths).exists()
    assert not paths.install_dir.exists()
    assert paths.bashrc.read_text() == "export A=1\n"
    assert paths.config_file.exists()
    assert "app" not in State.load(paths).data and len(removed) >= 5


def test_entry_runs_the_cli_for_cli_arguments(capsys):
    with pytest.raises(SystemExit) as exc:
        entry.main(["cli", "--version"])
    assert exc.value.code == 0 and "tfc " in capsys.readouterr().out


def test_child_processes_get_the_original_library_path(monkeypatch, frozen_at, tmp_path):
    frozen_at(tmp_path / install.EXECUTABLE)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/bundle/_internal")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/local/lib")
    monkeypatch.setenv("QT_PLUGIN_PATH", "/bundle/plugins")
    install.restore_environment(("LD_LIBRARY_PATH", "QT_PLUGIN_PATH"))
    import os
    assert os.environ["LD_LIBRARY_PATH"] == "/usr/local/lib" and "LD_LIBRARY_PATH_ORIG" not in os.environ
    assert "QT_PLUGIN_PATH" not in os.environ
