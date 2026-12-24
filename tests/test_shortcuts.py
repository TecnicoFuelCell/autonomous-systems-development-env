from tfc_devenman.modules import desktop, shell
from tfc_devenman.plan import apply, build_plan

from conftest import make_ctx


def only(ops, prefix):
    return [op for op in ops if op.id.startswith(prefix)]


def test_block_upsert_keeps_user_content():
    user = "export EDITOR=vim\nalias ll='ls -l'\n"
    block = shell.BLOCK_START + "\nalias tfce='tfc enter'\n" + shell.BLOCK_END + "\n"
    once = shell.upsert_block(user, block)
    twice = shell.upsert_block(once, block)
    assert once == twice
    assert once.startswith(user)
    assert shell.strip_block(once) == user


def test_block_has_aliases_and_completion(ctx):
    block = shell.render_block(ctx.resolved)
    assert "alias tfce='tfc enter'" in block
    assert 'compgen -W "vehicle core io simulation docker"' in block
    assert block.startswith(shell.BLOCK_START)


def test_turning_shell_off_removes_what_was_added(paths, runner):
    paths.bashrc.write_text("export EDITOR=vim\n")
    on = make_ctx(paths, runner)
    apply(only(build_plan(on), "shell:"), on)
    assert shell.BLOCK_START in paths.bashrc.read_text()
    assert (paths.bin_dir / "tfc").exists()

    off = make_ctx(paths, runner, {"shell": {"enabled": False}})
    ops = only(build_plan(off), "shell:")
    assert [op.kind for op in ops] == ["remove", "remove"]
    apply(ops, off)
    assert paths.bashrc.read_text() == "export EDITOR=vim\n"
    assert not (paths.bin_dir / "tfc").exists()


def test_foreign_tfc_command_is_left_alone(paths, runner):
    paths.bin_dir.mkdir(parents=True)
    (paths.bin_dir / "tfc").write_text("#!/bin/sh\necho someone else\n")
    ctx = make_ctx(paths, runner)
    assert not [op for op in build_plan(ctx) if op.id == "shell:launcher"]


def test_desktop_launcher_on_and_off(paths, runner):
    on = make_ctx(paths, runner, {"desktop": {"enabled": True, "on_desktop": True}})
    ops = only(build_plan(on), "desktop:")
    assert len(ops) == 1
    apply(ops, on)
    entry = paths.applications_dir / "tfc-autonomous.desktop"
    assert entry.exists() and (paths.desktop_dir / "tfc-autonomous.desktop").exists()
    text = entry.read_text()
    assert "Terminal=true" in text and "tfc_devenman enter" in text

    off = make_ctx(paths, runner)
    ops = only(build_plan(off), "desktop:")
    assert ops and ops[0].kind == "remove"
    apply(ops, off)
    assert not entry.exists()


def test_launcher_name_is_configurable_and_renames_the_launcher(paths, runner):
    on = make_ctx(paths, runner, {"desktop": {"enabled": True}})
    assert "Name=TFC tfc-autonomous\n" in desktop.render(on.resolved, ["tfc"])  # empty: automatic name
    apply(only(build_plan(on), "desktop:"), on)

    named = make_ctx(paths, runner, {"desktop": {"enabled": True, "name": "  Autonomous shell "}})
    ops = only(build_plan(named), "desktop:")
    assert len(ops) == 1  # the existing launcher is rewritten with the new name
    apply(ops, named)
    assert "Name=Autonomous shell\n" in (paths.applications_dir / "tfc-autonomous.desktop").read_text()


def test_launcher_name_must_fit_on_one_line(paths):
    from tfc_devenman import config as cfg

    for name, message in (("two\nlines", "one line"), ("x" * 61, "at most 60")):
        resolved, issues = cfg.resolve(cfg.effective_config({"desktop": {"name": name}}), paths.home, "x86")
        found = [i for i in cfg.validate(resolved, issues) if i.path == "desktop.name"]
        assert found and message in found[0].message


def test_desktop_launcher_with_explicit_terminal(ctx):
    ctx.resolved.desktop["terminal"] = "gnome-terminal"
    text = desktop.render(ctx.resolved, ["tfc"])
    assert "Exec=gnome-terminal -e tfc enter" in text and "Terminal=false" in text
