"""Where tfc-asdev keeps its files. Everything lives in the user's home."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

APP = "tfc-asdev"


@dataclass(frozen=True)
class AppPaths:
    home: Path

    @classmethod
    def for_user(cls, home: str | Path | None = None) -> "AppPaths":
        return cls(Path(home) if home is not None else Path.home())

    @property
    def config_dir(self) -> Path:
        return self.home / ".config" / APP

    @property
    def state_dir(self) -> Path:
        return self.home / ".local" / "state" / APP

    @property
    def config_file(self) -> Path:
        return self.config_dir / "config.json"

    @property
    def draft_file(self) -> Path:
        return self.config_dir / "config.draft.json"

    @property
    def compose_override(self) -> Path:
        return self.config_dir / "compose.yaml"

    @property
    def state_file(self) -> Path:
        return self.state_dir / "state.json"

    @property
    def logs_dir(self) -> Path:
        return self.state_dir / "logs"

    @property
    def bin_dir(self) -> Path:
        return self.home / ".local" / "bin"

    @property
    def applications_dir(self) -> Path:
        return self.home / ".local" / "share" / "applications"

    @property
    def desktop_dir(self) -> Path:
        return self.home / "Desktop"

    @property
    def bashrc(self) -> Path:
        return self.home / ".bashrc"

    def short(self, path: Path | str) -> str:
        """Show a path with ~ for the home folder."""
        p = str(path)
        h = str(self.home)
        if p == h:
            return "~"
        if p.startswith(h + os.sep) or p.startswith(h + "/"):
            return "~" + p[len(h):].replace(os.sep, "/")
        return p


def write_text_atomic(path: Path, text: str, mode: int | None = None) -> None:
    """Write a file so readers never see a partial version."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
