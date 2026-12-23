"""Entry point: tfc-devenman [--demo [--demo-fail build|clone|ssh|docker|nvidia]]."""

from __future__ import annotations

import argparse
import sys
import tempfile

import fluentqt

from tfc_devenman import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tfc-devenman", description="TFC autonomous-systems environment setup.")
    parser.add_argument("--demo", action="store_true", help="simulated machine in a throwaway home folder")
    parser.add_argument("--demo-fail", choices=["build", "clone", "ssh", "docker", "nvidia"],
                        help="show an error state in demo mode")
    parser.add_argument("--demo-existing", action="store_true",
                        help="in demo mode, pretend vehicle and core are already cloned")
    parser.add_argument("--demo-speed", type=float, default=1.0, help=argparse.SUPPRESS)
    parser.add_argument("--home", help=argparse.SUPPRESS)
    parser.add_argument("--smoke-test", action="store_true",
                        help=argparse.SUPPRESS)  # demo start, then quit: exit 0 when the app opened
    parser.add_argument("--version", action="version", version=f"tfc-devenman {__version__}")
    args = parser.parse_args(argv)
    if args.smoke_test:
        args.demo = True

    fluentqt.prepare_high_dpi_application()
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from tfc_devenman import config as cfg
    from tfc_devenman.gui import theme
    from tfc_devenman.gui.model import SetupModel
    from tfc_devenman.gui.window import MainWindow
    from tfc_devenman.gui.workers import run_async
    from tfc_devenman.paths import AppPaths
    from tfc_devenman.platform import PlatformInfo, detect
    from tfc_devenman.runner import SystemRunner

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("tfc-devenman")
    app.setDesktopFileName("tfc-devenman")  # matches the app-menu entry (window icon on Wayland)
    from tfc_devenman.install import QT_ENV, restore_environment

    restore_environment(QT_ENV)
    fluentqt.initialize_resources()

    if args.demo:
        from pathlib import Path

        from tfc_devenman.gui.demo import DEMO_PLATFORM, DemoRunner, seed_existing_clones
        home = args.home or tempfile.mkdtemp(prefix="tfc-devenman-demo-")
        runner = DemoRunner(fail=args.demo_fail, speed=args.demo_speed)
        if args.demo_existing:
            seed_existing_clones(runner, Path(home))
    else:
        home = args.home
        runner = SystemRunner()
    paths = AppPaths.for_user(home)

    # Theme and text size first, so the splash already looks right.
    try:
        saved = cfg.load_overrides(paths) or cfg.load_overrides(paths, draft=True) or {}
    except cfg.ConfigError:
        saved = {}
    ui = cfg.effective_config(saved).get("ui", {})
    theme.apply(ui.get("theme", "system"), ui.get("text_scale", 1.0))

    window = MainWindow(demo=args.demo)
    window.set_startup_ui(ui)
    window.show()
    window.show_splash()
    window.splash_step(1, "Detecting this computer")

    def detect_platform() -> PlatformInfo:
        return DEMO_PLATFORM if args.demo else detect(runner)

    def ready(platform: PlatformInfo) -> None:
        from tfc_devenman.plan import check_interrupted

        window.splash_step(2, "Loading your settings")
        model = SetupModel(paths, runner, platform)
        model.recovery = check_interrupted(model.context())[0]
        window.attach(model)
        if args.smoke_test:
            QTimer.singleShot(1500, lambda: app.exit(0 if window.stack.currentWidget() is not None else 1))

    if args.smoke_test:
        QTimer.singleShot(30000, lambda: app.exit(1))  # never got to the first page
    run_async(detect_platform, ready, lambda _trace: ready(PlatformInfo(None, "unknown", None, "Unknown")))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
