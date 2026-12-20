"""GUI tests: the settings model, and an offscreen end-to-end run in demo mode."""

import os
import time

import pytest

pytest.importorskip("fluentqt")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fluentqt  # noqa: E402
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tfc_asdev.gui.demo import DEMO_PLATFORM, DemoRunner  # noqa: E402
from tfc_asdev.gui.model import SetupModel  # noqa: E402
from tfc_asdev.paths import AppPaths  # noqa: E402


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
    from tfc_asdev.gui.window import MainWindow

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
    from tfc_asdev.gui.window import MainWindow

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


def test_failed_build_offers_retry(app, home):
    from tfc_asdev.gui.window import MainWindow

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
