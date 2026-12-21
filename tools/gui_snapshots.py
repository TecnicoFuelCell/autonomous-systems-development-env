"""Drive the GUI in demo mode through the main screens and save screenshots.

Usage: python tools/gui_snapshots.py [--out design/app] [--fail build] [--theme dark] [--scale 1.3]
Also a smoke test: any exception or failed expectation exits non-zero.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "0")

import fluentqt
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from tfc_asdev.gui import theme
from tfc_asdev.gui.demo import DEMO_PLATFORM, DemoRunner
from tfc_asdev.gui.model import SetupModel
from tfc_asdev.gui.window import MainWindow
from tfc_asdev.paths import AppPaths


def pump(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait_until(pred, timeout: float = 30.0, step: int = 50) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        pump(step)
    return False


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="design/app")
    p.add_argument("--fail", default=None)
    p.add_argument("--theme", default="light")
    p.add_argument("--scale", type=float, default=1.0)
    p.add_argument("--suffix", default="")
    p.add_argument("--splash", action="store_true", help="only capture the startup splash")
    p.add_argument("--dashboard-states", action="store_true", help="dashboard without / with a foreign container")
    p.add_argument("--existing", action="store_true", help="workspace step with repositories already cloned")
    args = p.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    app = QApplication.instance() or QApplication(sys.argv)
    fluentqt.initialize_resources()
    home = tempfile.mkdtemp(prefix="tfc-asdev-snap-")
    runner = DemoRunner(fail=args.fail, speed=12.0)
    model = SetupModel(AppPaths.for_user(home), runner, DEMO_PLATFORM)
    model.set_ui("theme", args.theme)
    model.set_ui("text_scale", args.scale)
    theme.apply(args.theme, args.scale)
    sfx = args.suffix or (f"-{args.theme}" + (f"-{args.fail}" if args.fail else ""))
    if args.splash:
        win = MainWindow(demo=True)
        win.resize(1440, 900)
        win.setBackdropEffect(fluentqt.BackdropEffect.Solid)
        win.show()
        win.show_splash()
        win.splash_step(1, "Detecting this computer")
        pump(700)
        path = out / f"00-splash{sfx}.png"
        win.grab().save(str(path))
        print(path)
        win.attach(model)
        assert wait_until(lambda: win.splash is None, 10), "splash was not dismissed"
        assert win.start_page is not None and win.stack.currentWidget() is win.start_page
        return 0
    if args.existing:
        from tfc_asdev.gui.demo import seed_existing_clones
        seed_existing_clones(runner, Path(home))
        model.rescan_clones()
        win = MainWindow(model, demo=True)
        win.resize(1440, 900)
        win.setBackdropEffect(fluentqt.BackdropEffect.Solid)
        win.show()
        assert wait_until(lambda: win.start_page is not None and win.start_page.start.isEnabled(), 10)
        win.start_page.start.click()
        assert wait_until(lambda: "vehicle" in model.found_clones and "core" in model.found_clones, 10)
        assert model.resolved.repo("core").folder == "core", model.resolved.repo("core").folder
        pump(400)
        win.grab().save(str(out / f"02f-existing-clones{sfx}.png"))
        win.wizard.go(3)
        assert wait_until(lambda: win.wizard.review.state == "ready", 10)
        ids = [op.id for op in win.wizard.review.ops]
        assert "repo:vehicle" not in ids and "repo:core" not in ids, ids
        pump(300)
        win.grab().save(str(out / f"02g-existing-review{sfx}.png"))
        print(out / f"02f-existing-clones{sfx}.png")
        return 0
    if args.dashboard_states:
        model.save()
        win = MainWindow(model, demo=True)
        win.resize(1440, 900)
        win.setBackdropEffect(fluentqt.BackdropEffect.Solid)
        win.show()
        dash = win.manage.dashboard
        assert wait_until(lambda: dash.status_text.text() == "Not created", 10), dash.status_text.text()
        pump(300)
        win.grab().save(str(out / f"15-dashboard-missing{sfx}.png"))
        runner.container_up = True  # a container with our name that we did not create
        dash.refresh()
        assert wait_until(lambda: "not created by" in dash.status_text.text(), 10)
        pump(300)
        win.grab().save(str(out / f"16-dashboard-foreign{sfx}.png"))
        print(out / f"15-dashboard-missing{sfx}.png")
        return 0
    win = MainWindow(model, demo=True)
    win.resize(1440, 900)
    win.setBackdropEffect(fluentqt.BackdropEffect.Solid)
    win.show()

    def snap(name: str) -> None:
        pump(250)
        path = out / f"{name}{sfx}.png"
        win.grab().save(str(path))
        print(path)

    # Start screen: wait for the system check.
    assert wait_until(lambda: win.start_page is not None and win.start_page.again.isEnabled()), "checks did not finish"
    snap("01-start")
    if args.fail in ("ssh", "docker"):
        return 0
    win.start_page.start.click()
    pump(200)
    snap("02-workspace")
    from tfc_asdev.gui.pages.forms import WorkspaceForm
    ws_form = win.wizard.findChild(WorkspaceForm)
    ws_form._add_folder("data")
    pump(400)
    snap("02b-add-folder")
    for dlg in win.findChildren(fluentqt.ContentDialog):
        dlg.close()
    pump(300)
    ws_form._pick_branch(model.resolved.repo("vehicle"))
    assert wait_until(lambda: model.resolved.repos[0].url in model.branch_cache, 10)
    pump(400)
    snap("02c-branch-picker")
    for pal in win.findChildren(fluentqt.CommandPalette):
        pal.close()
    pump(300)
    ws_form._repo_dialog(model.resolved.repo("simulation"))
    pump(400)
    snap("02d-repo-dialog")
    from tfc_asdev.gui.dialogs import pick_workspace
    sim = model.resolved.repo("simulation")
    pick_workspace(win, model, sim.url, "main", sim.workspace, lambda p: None)
    assert wait_until(lambda: (sim.url, "main") in model.tree_cache, 10)
    pump(400)
    snap("02e-workspace-picker")
    for pal in win.findChildren(fluentqt.CommandPalette):
        pal.close()
    for dlg in win.findChildren(fluentqt.ContentDialog):
        dlg.close()
    pump(300)
    win.wizard.go(1)
    snap("03-docker")
    model.set("container.name", "TFC autonomous")
    snap("03b-docker-invalid")
    model.set("container.name", "tfc-autonomous")
    win.wizard.go(2)
    snap("04-shortcuts")
    win.wizard.go(3)
    review = win.wizard.review
    assert wait_until(lambda: review.state == "ready"), f"plan not ready: {review.state}"
    snap("05-review")
    win.wizard.primary.click()
    assert wait_until(lambda: review.state == "running")
    assert wait_until(lambda: "docker:build" in review.progress and review.progress["docker:build"][0] >= 7, 60)
    snap("06-applying")
    review._show_output(next(op for op in review.ops if op.id == "docker:build"))
    pump(400)
    snap("07-build-view")
    review.stack.setCurrentWidget(review.page)
    assert wait_until(lambda: review.state in ("done", "failed"), 90), review.state
    snap("08-result")
    if review.state == "failed":
        review._show_output(next(op for op in review.ops if op.id == "docker:build"))
        pump(300)
        snap("09-build-failed")
        return 0
    win.wizard.primary.click()  # Finish
    assert wait_until(lambda: win.manage is not None and win.stack.currentWidget() is win.manage)
    assert wait_until(lambda: win.manage.dashboard.container_status is not None, 10)
    snap("10-dashboard")
    win.manage.nav.select("docker")
    model.set("container.default_enter", "simulation")
    snap("11-pending")
    model.discard()
    win.manage.nav.select("activity")
    snap("12-activity")
    from tfc_asdev import activity
    win.manage.activity._open(activity.list_runs(model.paths)[0])
    snap("12b-activity-steps")
    win.manage.nav.select("settings")
    snap("13-settings")
    win._show_text_size()
    snap("14-text-size")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
