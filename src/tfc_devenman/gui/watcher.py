"""Notice changes made outside the app while it is open, without polling.

Folders and files: kernel change notifications (QFileSystemWatcher, inotify on Linux).
Only the folders and files the app manages are watched, each one level deep, so work
inside a repository (builds, git) makes no noise. Docker: one `docker events` stream
for our container and image. Bursts of events lead to one check, a second later.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QProcess, QProcessEnvironment, QTimer, Signal

from tfc_devenman.gui.model import SetupModel
from tfc_devenman.runner import SystemRunner, clean_env

DEBOUNCE_MS = 800
SAFETY_MS = 60_000                  # slow re-check for what is not watched (e.g. a repository's remote)
RECONNECT_MS = (2_000, 60_000)      # docker events back-off: first, longest


def parse_event(line: str, names: tuple[str, ...]) -> str | None:
    """'container start tfc-autonomous' -> 'start' when the name is our container or image."""
    parts = line.strip().split(" ", 2)
    if len(parts) == 3 and parts[2] in names:
        return parts[1].split(":", 1)[0]  # 'exec_start: bash' -> 'exec_start'
    return None


class EnvironmentWatcher(QObject):
    changed = Signal()                # something the app manages changed (debounced)
    container_changed = Signal(str)   # docker action for our container or image: start, die, destroy, ...

    def __init__(self, model: SetupModel, is_visible, parent=None):
        super().__init__(parent)
        self.model = model
        self._is_visible = is_visible
        self._fs = QFileSystemWatcher(self)
        self._fs.directoryChanged.connect(self._poke)
        self._fs.fileChanged.connect(self._poke)
        self._debounce = QTimer(self, singleShot=True, interval=DEBOUNCE_MS)
        self._debounce.timeout.connect(self._fire)
        self._safety = QTimer(self, interval=SAFETY_MS)
        self._safety.timeout.connect(self._safety_check)
        self._safety.start()
        self._docker: QProcess | None = None
        self._reconnect_ms = RECONNECT_MS[0]
        self._stopping = False
        self._names: tuple[str, str] = ("", "")
        model.drift_checked.connect(self.rearm)
        self.rearm()
        self._start_docker()

    # ---------------------------------------------------------------- files and folders
    def watched(self) -> list[str]:
        return self._fs.directories() + self._fs.files()

    def rearm(self) -> None:
        """Watch what the saved settings say should exist (re-run after applies and saves)."""
        if not self.model.has_config:
            return
        paths = self.model.paths
        resolved = self.model.saved_resolved()
        self._names = (resolved.container_name, resolved.image)
        dirs = {resolved.code_dir, *resolved.layout.values(), paths.bin_dir, paths.applications_dir,
                paths.desktop_dir, paths.config_dir}
        wanted = {str(d) for d in (self._nearest(d) for d in dirs) if d is not None}
        # Files replaced by editors (save = write new file, rename) drop out of the watch; re-adding fixes it.
        wanted |= {str(f) for f in (paths.bashrc, paths.compose_override) if f.exists()}
        current = set(self.watched())
        if current - wanted:
            self._fs.removePaths(sorted(current - wanted))
        missing = [p for p in sorted(wanted) if p not in current or not Path(p).exists()]
        if missing:
            self._fs.addPaths(missing)

    def _nearest(self, path: Path) -> Path | None:
        """The folder itself, or its closest existing parent below home (home itself changes all the time)."""
        home = self.model.paths.home
        while not path.exists():
            if path == home or path.parent == path:
                return None
            path = path.parent
        return None if path == home else path

    def _poke(self, _path: str = "") -> None:
        self._debounce.start()

    def _fire(self) -> None:
        if self.model.applying:
            return  # the app is making the changes; it checks again when the apply ends
        self.rearm()
        self.changed.emit()

    def _safety_check(self) -> None:
        if self._is_visible() and not self.model.applying:
            self.changed.emit()

    # ---------------------------------------------------------------- docker
    def _start_docker(self) -> None:
        runner = self.model.runner
        if self._stopping or not isinstance(runner, SystemRunner) or not runner.which("docker"):
            return
        proc = QProcess(self)
        env = QProcessEnvironment()
        for key, value in clean_env().items():
            env.insert(key, value)
        proc.setProcessEnvironment(env)
        proc.setProcessChannelMode(QProcess.MergedChannels)
        proc.readyReadStandardOutput.connect(self._docker_output)
        proc.finished.connect(self._docker_finished)
        proc.started.connect(lambda: setattr(self, "_reconnect_ms", RECONNECT_MS[0]))
        proc.start("docker", ["events", "--filter", "type=container", "--filter", "type=image",
                              "--format", "{{.Type}} {{.Action}} {{.Actor.Attributes.name}}"])
        self._docker = proc

    def _docker_output(self) -> None:
        proc = self._docker
        if proc is None:
            return
        while proc.canReadLine():
            action = parse_event(bytes(proc.readLine()).decode(errors="replace"), self._names)
            if action:
                self.container_changed.emit(action)
                self._poke()

    def _docker_finished(self, *_args) -> None:
        self._docker = None
        if self._stopping:
            return
        # Docker restarted or is not running: try again, waiting longer each time.
        QTimer.singleShot(self._reconnect_ms, self._start_docker)
        self._reconnect_ms = min(self._reconnect_ms * 2, RECONNECT_MS[1])

    def stop(self) -> None:
        self._stopping = True
        self._safety.stop()
        if self._docker is not None:
            self._docker.kill()
            self._docker.waitForFinished(2000)
            self._docker = None
