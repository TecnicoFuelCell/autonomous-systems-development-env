"""Open a terminal window running a command (Dashboard Enter / Open in...)."""

from __future__ import annotations

import shutil
import subprocess

TERMINALS = [
    ("x-terminal-emulator", ["-e"]),
    ("gnome-terminal", ["--"]),
    ("konsole", ["-e"]),
    ("xfce4-terminal", ["-x"]),
    ("xterm", ["-e"]),
]


def open_terminal(command: list[str], preferred: str = "auto") -> str | None:
    """Start a terminal; returns an error message when no terminal is found."""
    candidates = TERMINALS
    if preferred and preferred != "auto":
        candidates = [(preferred, ["-e"])] + TERMINALS
    for name, flag in candidates:
        if shutil.which(name):
            try:
                subprocess.Popen([name, *flag, *command], start_new_session=True)
                return None
            except OSError as exc:
                return str(exc)
    return "No terminal app found. Run in a terminal: " + " ".join(command)
