"""Running external commands (docker, git, ssh, xauth).

All modules go through a Runner so they can be tested with FakeRunner.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

LineCallback = Callable[[str], None]


@dataclass
class Result:
    returncode: int
    stdout: str = ""
    stderr: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def output(self) -> str:
        return "\n".join(part for part in (self.stdout, self.stderr) if part)


def clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for docker/git: drop variables that could silently change behavior."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "TFC_"))}
    env["LC_ALL"] = "C.UTF-8"
    if extra:
        env.update(extra)
    return env


class Runner:
    cancelled: bool = False

    def cancel(self) -> None:
        """Stop the command currently streaming (used by Stop build)."""
        self.cancelled = True

    def reset_cancel(self) -> None:
        self.cancelled = False

    def run(self, cmd: Sequence[str], *, cwd: str | None = None, env: dict[str, str] | None = None,
            timeout: float | None = 60, input: str | None = None) -> Result:
        raise NotImplementedError

    def stream(self, cmd: Sequence[str], on_line: LineCallback, *, cwd: str | None = None,
               env: dict[str, str] | None = None) -> int:
        """Run a command, calling on_line for every output line (stdout and stderr merged)."""
        raise NotImplementedError

    def which(self, name: str) -> str | None:
        raise NotImplementedError

    def exec(self, cmd: Sequence[str], env: dict[str, str] | None = None) -> None:
        """Replace the current process (used by tfc enter)."""
        raise NotImplementedError


class SystemRunner(Runner):
    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None

    def cancel(self) -> None:
        super().cancel()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.terminate()

    def run(self, cmd, *, cwd=None, env=None, timeout=60, input=None) -> Result:
        try:
            proc = subprocess.run(list(cmd), cwd=cwd, env=env if env is not None else clean_env(),
                                  input=input, capture_output=True, text=True, timeout=timeout)
        except FileNotFoundError:
            return Result(127, "", f"{cmd[0]}: command not found")
        except subprocess.TimeoutExpired as exc:
            return Result(124, exc.stdout or "", (exc.stderr or "") + f"\n{cmd[0]}: timed out")
        return Result(proc.returncode, proc.stdout, proc.stderr)

    def stream(self, cmd, on_line, *, cwd=None, env=None) -> int:
        try:
            proc = subprocess.Popen(list(cmd), cwd=cwd, env=env if env is not None else clean_env(),
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    bufsize=1, errors="replace")
        except FileNotFoundError:
            on_line(f"{cmd[0]}: command not found")
            return 127
        assert proc.stdout is not None
        self._proc = proc
        try:
            for line in proc.stdout:
                on_line(line.rstrip("\n"))
            return proc.wait()
        except KeyboardInterrupt:
            proc.terminate()
            proc.wait()
            raise
        finally:
            self._proc = None

    def which(self, name: str) -> str | None:
        return shutil.which(name)

    def exec(self, cmd, env=None) -> None:
        os.execvpe(cmd[0], list(cmd), env if env is not None else clean_env())


Matcher = Callable[[Sequence[str]], bool]
Response = Result | Callable[[Sequence[str]], Result]


@dataclass
class FakeRunner(Runner):
    """Test double: answers commands from a list of (matcher, response) rules."""

    rules: list[tuple[Matcher, Response, list[str]]] = field(default_factory=list)
    calls: list[list[str]] = field(default_factory=list)
    available: set[str] = field(default_factory=lambda: {"docker", "git", "ssh", "xauth", "nvidia-smi"})
    default: Result = field(default_factory=lambda: Result(0))
    exec_calls: list[list[str]] = field(default_factory=list)

    def on(self, prefix: Iterable[str], result: Response, lines: Iterable[str] = ()) -> "FakeRunner":
        pre = list(prefix)
        self.rules.append((lambda cmd: list(cmd[:len(pre)]) == pre, result, list(lines)))
        return self

    def _find(self, cmd) -> tuple[Result, list[str]]:
        for matcher, response, lines in reversed(self.rules):
            if matcher(cmd):
                res = response(cmd) if callable(response) else response
                return res, lines
        return self.default, []

    def run(self, cmd, *, cwd=None, env=None, timeout=60, input=None) -> Result:
        self.calls.append(list(cmd))
        return self._find(cmd)[0]

    def stream(self, cmd, on_line, *, cwd=None, env=None) -> int:
        self.calls.append(list(cmd))
        res, lines = self._find(cmd)
        for line in lines or (res.output.splitlines() if res.output else []):
            on_line(line)
        return res.returncode

    def which(self, name: str) -> str | None:
        return f"/usr/bin/{name}" if name in self.available else None

    def exec(self, cmd, env=None) -> None:
        self.exec_calls.append(list(cmd))
