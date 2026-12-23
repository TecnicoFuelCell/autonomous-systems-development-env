import json
from pathlib import Path

from tfc_devenman import config as cfg


def resolve(home: Path, overrides: dict | None = None, platform: str | None = "x86"):
    effective = cfg.effective_config(overrides or {})
    resolved, issues = cfg.resolve(effective, home, platform)
    return resolved, cfg.validate(resolved, issues)


def test_recommended_settings_are_valid(home):
    resolved, issues = resolve(home)
    assert cfg.errors_only(issues) == []
    assert resolved.layout["root"] == home / "tfc-autonomous"
    assert resolved.layout["code"] == home / "tfc-autonomous" / "repositories"
    assert resolved.layout["logs"] == home / "tfc-autonomous" / "data" / "logs"
    assert resolved.image == "tfc-ros2-jazzy:x86"
    assert resolved.container_name == "tfc-autonomous"
    assert [r.id for r in resolved.enabled_repos] == ["vehicle", "core", "io", "simulation", "docker"]
    assert resolved.mounts[0].host == resolved.layout["code"]
    assert resolved.mounts[0].container == "/workspace"


def test_image_tag_follows_architecture(home):
    resolved, _ = resolve(home, platform="arm")
    assert resolved.image == "tfc-ros2-jazzy:arm"
    resolved, _ = resolve(home, {"platform": "x86"}, platform="arm")
    assert resolved.platform == "x86"


def test_old_platform_names_still_work(home):
    resolved, issues = resolve(home, {"platform": "jetson"}, platform="x86")
    assert resolved.platform == "arm" and resolved.image == "tfc-ros2-jazzy:arm"
    assert not [i for i in issues if i.path == "platform"]
    resolved, _ = resolve(home, {"platform": "desktop"}, platform="arm")
    assert resolved.platform == "x86"


def test_diff_stores_only_changes():
    defaults = cfg.load_defaults()
    effective = cfg.effective_config({"container": {"name": "mine"}})
    assert cfg.diff(effective, defaults) == {"container": {"name": "mine"}}
    assert cfg.diff(defaults, defaults) == {}


def test_lists_are_replaced_not_merged():
    effective = cfg.effective_config({"container": {"mounts": [{"host": "${code}", "container": "/workspace"}]}})
    assert len(effective["container"]["mounts"]) == 1


def test_save_and_load_round_trip(paths):
    effective = cfg.effective_config({"ui": {"theme": "dark"}})
    saved = cfg.save_overrides(paths, effective)
    assert saved == {"ui": {"theme": "dark"}}
    on_disk = json.loads(paths.config_file.read_text())
    assert on_disk == {"version": 1, "ui": {"theme": "dark"}}
    assert cfg.load_overrides(paths) == {"ui": {"theme": "dark"}}


def test_no_config_yet(paths):
    assert cfg.load_overrides(paths) is None


def test_broken_config_is_reported(paths):
    paths.config_dir.mkdir(parents=True)
    paths.config_file.write_text("{ nope")
    try:
        cfg.load_overrides(paths)
    except cfg.ConfigError as exc:
        assert "not valid JSON" in str(exc)
    else:
        raise AssertionError("expected ConfigError")


def test_draft_is_removed_after_save(paths):
    cfg.save_overrides(paths, cfg.effective_config({}), draft=True)
    assert paths.draft_file.exists()
    cfg.save_overrides(paths, cfg.effective_config({}))
    assert not paths.draft_file.exists()


def test_reset_value_and_customized():
    overrides = {"container": {"name": "mine", "default_enter": "simulation"}}
    assert cfg.is_customized(overrides, "container.name")
    out = cfg.reset_value(overrides, "container.name")
    assert out == {"container": {"default_enter": "simulation"}}
    out = cfg.reset_value(out, "container.default_enter")
    assert out == {}


def test_layout_references_and_loops(home):
    layout, issues = cfg.resolve_layout({"root": "~/x", "code": "${root}/c"}, home)
    assert layout["code"] == home / "x" / "c" and not issues
    _, issues = cfg.resolve_layout({"a": "${b}/x", "b": "${a}/y"}, home)
    assert any("loop" in i.message for i in issues)
    _, issues = cfg.resolve_layout({"root": "${nope}/x"}, home)
    assert any("Unknown folder" in i.message for i in issues)
    _, issues = cfg.resolve_layout({"root": "relative/path"}, home)
    assert any("full path" in i.message for i in issues)


def test_posix_home_and_single_issue_per_folder():
    resolved, issues = cfg.resolve(cfg.effective_config({}), Path("/home/u"), "arm")
    assert cfg.errors_only(issues) == []
    assert len(resolved.mounts) == 3
    _, issues = cfg.resolve_layout({"root": "relative", "code": "${root}/c", "data": "${root}/d"}, Path("/home/u"))
    assert [i.path for i in issues] == ["layout.root"]


def test_container_name_validation(home):
    _, issues = resolve(home, {"container": {"name": "TFC autonomous"}})
    assert any(i.path == "container.name" and i.message == cfg.CONTAINER_NAME_HINT for i in issues)


def test_duplicate_container_path(home):
    mounts = cfg.load_defaults()["container"]["mounts"]
    mounts[2]["container"] = "/data/logs"
    _, issues = resolve(home, {"container": {"mounts": mounts}})
    dup = [i for i in issues if i.path == "container.mounts[2].container"]
    assert dup and "already used by logs" in dup[0].message


def test_removing_a_recommended_folder_is_remembered(paths):
    effective = cfg.effective_config({})
    del effective["layout"]["rosbags"]
    effective["container"]["mounts"] = [m for m in effective["container"]["mounts"] if m["host"] != "${rosbags}"]
    overrides = cfg.save_overrides(paths, effective)
    assert overrides["layout"] == {"rosbags": None}
    reloaded = cfg.effective_config(cfg.load_overrides(paths))
    assert "rosbags" not in reloaded["layout"]
    resolved, issues = cfg.resolve(reloaded, paths.home, "x86")
    assert cfg.errors_only(cfg.validate(resolved, issues)) == []


def test_mount_of_removed_folder_is_explained(home):
    _, issues = resolve(home, {"layout": {"rosbags": None}})
    msg = next(i.message for i in issues if i.path == "container.mounts[2].host")
    assert "rosbags no longer exists" in msg


def test_folder_tree_and_keys():
    layout = cfg.load_defaults()["layout"]
    nodes = cfg.folder_tree(layout)
    assert [(n.key, n.depth, n.name) for n in nodes] == [
        ("root", 0, "~/tfc-autonomous"), ("code", 1, "repositories"), ("data", 1, "data"),
        ("logs", 2, "logs"), ("rosbags", 2, "rosbags")]
    assert cfg.descendants(layout, "data") == ["data", "logs", "rosbags"]
    assert cfg.new_folder_key(layout, "My Maps") == "my_maps"
    assert cfg.new_folder_key(layout, "logs") == "logs_2"


def test_default_enter_must_be_enabled_and_mounted(home):
    _, issues = resolve(home, {"container": {"default_enter": "nope"}})
    assert any(i.path == "container.default_enter" for i in issues)
    _, issues = resolve(home, {"container": {"mounts": [{"host": "${logs}", "container": "/workspace"}]}})
    assert any(i.path == "container.default_enter" and "not inside" in i.message for i in issues)
    _, issues = resolve(home, {"container": {"default_enter": "/workspace/anything"}})
    assert not any(i.path == "container.default_enter" for i in issues)


def test_container_path_for(home):
    resolved, _ = resolve(home)
    vehicle = resolved.repo_path(resolved.repo("vehicle"))
    assert cfg.container_path_for(resolved, vehicle) == "/workspace/autonomous-systems-vehicle"
    assert cfg.container_path_for(resolved, resolved.layout["logs"]) == "/data/logs"
    assert cfg.container_path_for(resolved, home / "elsewhere") is None


def test_export_is_portable_and_import_round_trips(home):
    overrides = {"platform": "arm", "layout": {"root": str(home / "work")}, "ui": {"theme": "dark"}}
    exported = cfg.export_config(overrides, home, platform="x86", hostname="pc")
    assert exported["kind"] == "tfc-devenman-config"
    assert exported["config"]["layout"]["root"] == "~/work"
    assert "platform" not in exported["config"]
    with_machine = cfg.export_config(overrides, home, machine=True)
    assert with_machine["config"]["platform"] == "arm"
    imported, issues = cfg.import_config(exported)
    assert not issues
    assert imported == {"layout": {"root": "~/work"}, "ui": {"theme": "dark"}}


def test_import_rejects_other_files():
    _, issues = cfg.import_config({"hello": 1})
    assert issues and "not a tfc-devenman" in issues[0].message
    _, issues = cfg.import_config({"kind": "tfc-devenman-config", "version": 99, "config": {}})
    assert issues and "newer" in issues[0].message
