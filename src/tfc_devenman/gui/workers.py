"""Run checks, planning and applying in background threads; results arrive as Qt signals."""

from __future__ import annotations

import threading
import traceback
from typing import Callable

from PySide6.QtCore import QObject, Signal

from tfc_devenman.plan import Op, OpResult


class Bridge(QObject):
    """Signals emitted from worker threads are delivered on the GUI thread (queued)."""

    done = Signal(object)
    failed = Signal(str)
    op_started = Signal(object)
    op_output = Signal(object, str)
    op_progress = Signal(object, int, int, str)
    op_finished = Signal(object)


_ALIVE: set[Bridge] = set()


def run_async(fn: Callable[[], object], on_done: Callable[[object], None],
              on_error: Callable[[str], None] | None = None) -> Bridge:
    bridge = Bridge()
    _ALIVE.add(bridge)
    bridge.done.connect(on_done)
    if on_error:
        bridge.failed.connect(on_error)
    bridge.done.connect(lambda *_: _ALIVE.discard(bridge))
    bridge.failed.connect(lambda *_: _ALIVE.discard(bridge))

    def target():
        try:
            result = fn()
        except Exception:  # surfaced in the UI, never swallowed
            bridge.failed.emit(traceback.format_exc())
            return
        bridge.done.emit(result)

    threading.Thread(target=target, daemon=True).start()
    return bridge


class BridgeListener:
    """plan.Listener that forwards events to the GUI thread."""

    def __init__(self, bridge: Bridge):
        self.bridge = bridge

    def on_start(self, op: Op) -> None:
        self.bridge.op_started.emit(op)

    def on_output(self, op: Op, line: str) -> None:
        self.bridge.op_output.emit(op, line)

    def on_progress(self, op: Op, current: int, total: int, text: str) -> None:
        self.bridge.op_progress.emit(op, current, total, text)

    def on_finish(self, result: OpResult) -> None:
        self.bridge.op_finished.emit(result)
