"""One apply at a time, across the app and `tfc apply` (an OS file lock, released if the process dies)."""

from __future__ import annotations

import os
import sys

from tfc_devenman.paths import AppPaths


class LockBusy(Exception):
    def __init__(self, owner: str):
        super().__init__(owner)
        self.owner = owner


_HELD_HERE: dict[str, str] = {}  # lock path -> label, for locks this process holds


class RunLock:
    def __init__(self, paths: AppPaths):
        self.path = paths.state_dir / "apply.lock"
        self._fd: int | None = None

    def acquire(self, label: str = "tfc-devenman") -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            _lock(fd)
        except OSError:
            owner = _read(fd) or _HELD_HERE.get(str(self.path), "")
            os.close(fd)
            raise LockBusy(owner or "another tfc-devenman process")
        os.ftruncate(fd, 0)
        os.write(fd, f"{label} (pid {os.getpid()})".encode())
        self._fd = fd
        _HELD_HERE[str(self.path)] = label

    def release(self) -> None:
        if self._fd is not None:
            try:
                os.ftruncate(self._fd, 0)
                _unlock(self._fd)
            finally:
                os.close(self._fd)
                self._fd = None
                _HELD_HERE.pop(str(self.path), None)

    def held_here(self) -> str | None:
        """Label when this process holds the lock (e.g. the app stopping the container)."""
        return _HELD_HERE.get(str(self.path))

    def held_elsewhere(self) -> str | None:
        """Owner description when another process holds the lock, else None."""
        if self.held_here() is not None:
            return None
        try:
            self.acquire("probe")
        except LockBusy as busy:
            return busy.owner
        self.release()
        return None

    def __enter__(self) -> "RunLock":
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()


def _read(fd: int) -> str:
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        return os.read(fd, 200).decode(errors="replace").strip()
    except OSError:
        return ""


if sys.platform == "win32":  # development machine
    import msvcrt

    def _lock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

    def _read(fd: int) -> str:  # noqa: F811 - a locked byte cannot be read on Windows
        return ""
else:
    import fcntl

    def _lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)
