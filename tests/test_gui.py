"""GUI tests: the settings model, and an offscreen end-to-end run in demo mode."""

import os
import time

import pytest

pytest.importorskip("fluentqt")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fluentqt  # noqa: E402
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tfc_devenman.gui.demo import DEMO_PLATFORM, DemoRunner  # noqa: E402
from tfc_devenman.gui.model import SetupModel  # noqa: E402
from tfc_devenman.paths import AppPaths  # noqa: E402


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    fluentqt.initialize_resources()
    return a


def pump(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait_until(pred, timeout: float = 30.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        pump(30)
    return False


def make_model(home, fail=None) -> SetupModel:
    return SetupModel(AppPaths.for_user(home), DemoRunner(fail=fail, speed=50.0), DEMO_PLATFORM)


def test_model_pending_errors_and_draft(app, home):
    m = make_model(home)
    assert not m.has_config and m.pending_keys() == []
    m.set("container.name", "TFC autonomous")
    assert m.step_has_errors(1) and not m.step_has_errors(0)
    assert m.issue_at("container.name").startswith("Use lowercase")
    m.set("container.name", "mine")
    m.save_draft()
    assert m.paths.draft_file.exists()
    assert make_model(home).get("container.name") == "mine"

    m.save()
    assert m.has_config and not m.paths.draft_file.exists() and m.pending_keys() == []
    m.set("container.default_enter", "simulation")
    assert m.pending_keys() == ["container.default_enter"]
    m.discard()
    assert m.pending_keys() == []


def test_preferences_save_immediately(app, home):
    m = make_model(home)
    m.save()
    m.set_ui("theme", "dark")
    m.set_ui("text_scale", 1.3)
    assert m.pending_keys() == []
    again = make_model(home)
    assert again.get("ui.theme") == "dark" and again.get("ui.text_scale") == 1.3


def test_splash_dismisses_into_the_app(app, home):
    from tfc_devenman.gui.window import MainWindow

    win = MainWindow(demo=True)
    win.show()
    win.show_splash()
    win._ui_set("theme", "dark")  # usable before the model exists
    win.attach(make_model(home))
    assert win.model.get("ui.theme") == "dark"
    assert wait_until(lambda: win.splash is None, 10)
    assert win.stack.currentWidget() is win.start_page
    win.close()


def test_first_run_end_to_end(app, home):
    from tfc_devenman.gui.window import MainWindow

    m = make_model(home)
    win = MainWindow(m, demo=True)
    win.show()
    assert wait_until(lambda: win.start_page.start.isEnabled())
    win.start_page.start.click()
    win.wizard.go(3)
    review = win.wizard.review
    assert wait_until(lambda: review.state == "ready")
    win.wizard.primary.click()
    assert wait_until(lambda: review.state == "done", 60), review.state
    assert m.has_config
    assert (home / "tfc-autonomous" / "repositories" / "autonomous-systems-vehicle" / ".git").is_dir()
    assert m.paths.compose_override.exists()
    win.wizard.primary.click()
    assert win.stack.currentWidget() is win.manage
    win.close()


def test_running_apply_stays_visible_and_is_the_only_one(app, home):
    from tfc_devenman.gui.window import MainWindow
    from tfc_devenman.state import State

    m = make_model(home)
    m.save()
    win = MainWindow(m, demo=True)
    win.show()
    manage = win.manage
    manage._open_review()
    assert wait_until(lambda: manage.review.state == "ready")
    manage._review_primary()
    assert wait_until(lambda: "docker:build" in manage.review.started, 60)
    # No event processing below until the stop: the run cannot finish meanwhile.
    manage.nav.select("workspace")
    assert win.run_indicator.isVisible() and manage.pending_box.isVisible()
    assert not manage.docker_rebuild.isEnabled() and not manage.dashboard.rebuild.isEnabled()
    ops = list(manage.review.ops)
    manage._rebuild()
    assert manage.review.ops == ops and manage.review.state == "running"
    assert manage.stack.currentWidget() is manage.review_page
    win.show_wizard(0)
    assert win.wizard is None

    win.close()  # asks first
    assert win.isVisible()
    win._close_when_idle = True
    m.run.view.stop()
    assert wait_until(lambda: not win.isVisible(), 30)
    assert manage.review.state == "failed" and "run" not in State.load(m.paths).data


def test_overlays_keep_an_arrow_cursor_when_the_frame_leaves_a_resize_cursor(app, home):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget

    from tfc_devenman.gui.window import MainWindow

    win = MainWindow(make_model(home), demo=True)
    win.show()
    win.setCursor(Qt.SizeHorCursor)  # what the frame leaves behind after a missed leave event
    dialog = fluentqt.ContentDialog(win)
    dialog.setTitle("Test")
    dialog.open()
    palette = fluentqt.CommandPalette(win)
    pump(100)
    assert dialog.cursor().shape() == Qt.ArrowCursor
    assert palette.cursor().shape() == Qt.ArrowCursor
    for zone in win.findChildren(QWidget):
        if zone.objectName().startswith("fluentWindowResizeHitZone"):
            assert zone.cursor().shape() != Qt.ArrowCursor
    dialog.close()
    win.close()


def test_settings_without_system_changes_are_saved_by_apply(app, home):
    from tfc_devenman.gui.window import MainWindow

    m = make_model(home)
    win = MainWindow(m, demo=True)
    win.show()
    assert wait_until(lambda: win.start_page.start.isEnabled())
    win.start_page.start.click()
    win.wizard.go(3)
    review = win.wizard.review
    assert wait_until(lambda: review.state == "ready")
    assert review.ops[0].id == "settings:save"  # first run: the settings are saved by the apply
    win.wizard.primary.click()
    assert wait_until(lambda: review.state == "done", 60), review.state
    assert m.has_config and m.pending_keys() == []
    win.wizard.primary.click()

    manage = win.manage
    m.set("container.default_enter", "simulation")
    m.set("repos.vehicle.workspace", "ros2_ws_other")
    assert manage.pending_box.isVisible()
    manage._open_review()
    assert wait_until(lambda: manage.review.state == "ready", 10), manage.review.state
    assert [op.id for op in manage.review.ops] == ["settings:save"]
    assert "tfc enter default: simulation" in manage.review.ops[0].detail
    manage._review_primary()
    assert wait_until(lambda: manage.review.state == "done", 10), manage.review.state
    assert m.pending_keys() == []
    assert make_model(home).get("container.default_enter") == "simulation"
    win.close()


def test_changes_outside_the_app_are_shown_without_a_popup(app, home):
    import shutil

    from tfc_devenman.gui.window import MainWindow

    m = make_model(home)
    win = MainWindow(m, demo=True)
    win.show()
    assert wait_until(lambda: win.start_page.start.isEnabled())
    win.start_page.start.click()
    win.wizard.go(3)
    review = win.wizard.review
    assert wait_until(lambda: review.state == "ready")
    win.wizard.primary.click()
    assert wait_until(lambda: review.state == "done", 60), review.state
    win.wizard.primary.click()
    manage = win.manage
    assert wait_until(lambda: not m._drift_checking, 10) and m.drift == []

    shutil.rmtree(m.resolved.repo_path(m.resolved.repo("vehicle")))  # deleted while the app was "closed"
    m.refresh_drift(force=True)
    assert wait_until(lambda: m.drift, 10)
    assert m.drift_in("Workspace")[0].text == "vehicle was removed"
    assert manage.nav.items["workspace"].badges.count() == 1
    assert manage.dashboard.notice.count() == 1
    manage.nav.select("workspace")
    assert manage.pending_box.isVisible()
    notes = [n for n in manage.workspace_form.findChildren(w_inline_error()) if n.isVisible() and n._label.text()]
    assert any("Vehicle was removed" in n._label.text() for n in notes)
    win.close()


def test_changes_while_the_app_is_open_show_up_without_a_refresh(app, home):
    import shutil

    from tfc_devenman.gui.window import MainWindow
    from tfc_devenman.modules import shell

    m = make_model(home)
    win = MainWindow(m, demo=True)
    win.show()
    assert wait_until(lambda: win.start_page.start.isEnabled())
    win.start_page.start.click()
    win.wizard.go(3)
    review = win.wizard.review
    assert wait_until(lambda: review.state == "ready")
    win.wizard.primary.click()
    assert wait_until(lambda: review.state == "done", 60), review.state
    win.wizard.primary.click()
    watcher = win.manage.watcher
    assert wait_until(lambda: not m._drift_checking and m.drift == [], 10)
    watched = watcher.watched()
    assert str(m.resolved.code_dir) in watched and str(m.paths.bashrc) in watched
    assert str(home) not in watched

    shutil.rmtree(m.resolved.repo_path(m.resolved.repo("core")))
    assert wait_until(lambda: any(d.text == "core was removed" for d in m.drift), 10), m.drift
    m.paths.bashrc.write_text(shell.strip_block(m.paths.bashrc.read_text()))
    assert wait_until(lambda: any("Aliases" in d.text for d in m.drift), 10), m.drift
    win.close()


def test_docker_events_are_filtered_to_our_container_and_image():
    from tfc_devenman.gui.watcher import parse_event

    names = ("tfc-autonomous", "tfc-ros2-jazzy:x86")
    assert parse_event("container die tfc-autonomous\n", names) == "die"
    assert parse_event("container exec_start: bash -l tfc-autonomous", names) is None
    assert parse_event("image delete tfc-ros2-jazzy:x86", names) == "delete"
    assert parse_event("container start some-other-container", names) is None
    assert parse_event("garbage", names) is None


def test_an_available_update_shows_in_settings_and_on_the_dashboard(app, home):
    from tfc_devenman.gui.window import MainWindow
    from tfc_devenman.update import Release

    m = make_model(home)
    m.save()
    m.refresh_drift = lambda force=False: None  # nothing applied here; drift would take the Dashboard notice
    win = MainWindow(m, demo=True)
    win.show()
    manage = win.manage
    manage.nav.select("settings")
    assert not manage.settings.update_row.isVisible()  # hidden until an update is known
    manage.nav.select("dashboard")
    m.update_release = Release("9.9.9", "https://example/releases/tag/v9.9.9", "https://dl/a", "https://dl/s")
    m.update_changed.emit()
    pump(100)
    bars = [manage.dashboard.notice.itemAt(i).widget() for i in range(manage.dashboard.notice.count())]
    assert any("9.9.9" in b.title() for b in bars if hasattr(b, "title"))
    manage.nav.select("settings")
    pump(100)
    row = manage.settings.update_row
    assert row.isVisible() and row.title.text() == "Version 9.9.9 is available"
    assert not row.button.isVisible()  # running from source: no install button, git pull instead
    win.close()


def test_stopping_the_container_is_not_reported_as_another_apply(app, home):
    from tfc_devenman.gui.window import MainWindow
    from tfc_devenman.runlock import RunLock

    m = make_model(home)
    m.save()
    m.refresh_drift = lambda force=False: None
    win = MainWindow(m, demo=True)
    win.show()
    dash = win.manage.dashboard
    with RunLock(m.paths):  # what the Dashboard holds while `docker compose stop` runs
        dash._show_notice()
        texts = [dash.notice.itemAt(i).widget().title() for i in range(dash.notice.count())]
        assert "Another apply is running" not in texts
    win.close()


def w_inline_error():
    from tfc_devenman.gui.widgets import InlineError
    return InlineError


def test_failed_build_offers_retry(app, home):
    from tfc_devenman.gui.window import MainWindow

    m = make_model(home, fail="build")
    win = MainWindow(m, demo=True)
    win.show()
    assert wait_until(lambda: win.start_page.start.isEnabled())
    win.start_page.start.click()
    win.wizard.go(3)
    review = win.wizard.review
    assert wait_until(lambda: review.state == "ready")
    win.wizard.primary.click()
    assert wait_until(lambda: review.state == "failed", 60), review.state
    assert win.wizard.primary.text() == "Retry"
    build = review.results["docker:build"]
    assert build.error.title == "No space left on device"
    assert review.results["docker:container"].status.value == "blocked"
    m.runner.fail = None
    win.wizard.primary.click()
    assert wait_until(lambda: review.state == "done", 60), review.state
    win.close()
