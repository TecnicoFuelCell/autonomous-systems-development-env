"""Review & apply: the planned changes, live progress, errors and Retry; plus the output view."""

from __future__ import annotations

import copy
import re
import time

import fluentqt
from fluentqt import FontRole
from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileDialog, QStackedWidget, QVBoxLayout, QWidget

from tfc_devenman.compose import parse_step
from tfc_devenman.gui import widgets as w
from tfc_devenman.gui.model import SetupModel
from tfc_devenman.gui.workers import Bridge, BridgeListener, run_async
from tfc_devenman.modules import settings as settings_mod
from tfc_devenman.plan import GROUPS, ApplyBusy, Op, OpResult, Status, apply, build_plan

GROUP_ICONS = {"Settings": "settings", "Workspace": "workspace", "Docker": "docker", "Shortcuts": "shortcuts"}
CACHED_RE = re.compile(r"^#(\d+) CACHED$")
NUM_RE = re.compile(r"^#(\d+) \[")


def fmt_elapsed(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m}:{s:02d}"


# --------------------------------------------------------------------------
# Output / build view
# --------------------------------------------------------------------------

class OutputView(QWidget):
    back = Signal()
    stop_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.op: Op | None = None
        self.started = 0.0
        self.running = False
        self._num_to_step: dict[int, int] = {}

        self.title = w.label("", FontRole.Subtitle)
        self.icon = w.Icon("docker", 24)
        self.elapsed = w.label("", FontRole.Body, w.SECONDARY)
        self.timer_icon = w.Icon("timer", 16, "textSecondary")
        self.stop = w.button("Stop build", "stop", on_click=self.stop_requested.emit)
        header = w.hbox(w.icon_button("back", "Back to Review & apply", self.back.emit), self.icon, self.title,
                        "stretch", self.timer_icon, self.elapsed, 12, self.stop, spacing=8)

        self.step = w.label("", FontRole.BodyStrong)
        self.step_text = w.label("", FontRole.Body, w.SECONDARY, elide=Qt.ElideRight)
        self.legend = w.widget_of(w.hbox(w.legend_item("cached", "Cached"), 12, w.legend_item("built", "Built"), 12,
                                         w.legend_item("running", "Running"), 12,
                                         w.legend_item("failed", "Failed"), 12,
                                         w.legend_item("waiting", "Waiting"), spacing=0))
        step_layout = w.hbox(self.step, spacing=8)
        step_layout.addWidget(self.step_text, 1)
        step_layout.addSpacing(16)
        step_layout.addWidget(self.legend)
        self.step_row = w.widget_of(step_layout)
        self.strip = w.LayerStrip()
        self.banner = QVBoxLayout()
        self.banner.setContentsMargins(0, 0, 0, 0)
        self.follow = fluentqt.ToggleSwitch(isOn=True, onContent="Follow", offContent="Follow")
        self.log = w.LogView()
        self.follow.toggled.connect(lambda on: self.log.set_follow(bool(on)))
        toolbar = w.hbox("stretch", self.follow, 8, w.icon_button("copy", "Copy output", self._copy),
                         w.icon_button("save", "Save log", self._save), spacing=4)
        log_card = fluentqt.Card()
        log_card.setLayout(w.vbox(self.log, margins=(1, 1, 1, 1)))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(32, 20, 32, 20)
        lay.setSpacing(12)
        lay.addLayout(header)
        lay.addWidget(self.step_row)
        lay.addWidget(self.strip)
        lay.addLayout(self.banner)
        lay.addLayout(toolbar)
        lay.addWidget(log_card, 1)
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._update_elapsed)

    @property
    def is_build(self) -> bool:
        return bool(self.op and self.op.id == "docker:build")

    def open(self, op: Op, lines: list[str], result: OpResult | None, started: float | None,
             progress: tuple[int, int, str] | None) -> None:
        self.op = op
        self._num_to_step.clear()
        self.strip.reset()
        self.step.setText("Starting build")
        self.step_text.setText("")
        self.log.set_lines([])
        for line in lines:
            self._track(line)
        self.log.set_lines(lines)
        if progress:
            self.set_progress(*progress)
        self.started = started or time.monotonic()
        self.icon.set_name("docker" if self.is_build else "output")
        self.legend.setVisible(self.is_build)
        self.strip.setVisible(self.is_build)
        self.step_row.setVisible(self.is_build)
        self.set_result(result)

    def set_result(self, result: OpResult | None) -> None:
        w.clear_layout(self.banner)
        self.running = result is None or result.status == Status.RUNNING
        self.stop.setVisible(self.running and self.is_build)
        self.timer_icon.setVisible(self.is_build)
        self.elapsed.setVisible(self.is_build)
        title = self.op.title if self.op else ""
        if self.is_build:
            title = "Building image" if self.running else "Build failed" if result.status == Status.FAILED else "Image built"
        else:
            title = f"Output · {title}"
        self.title.setText(title)
        if self.running:
            self._tick.start()
        else:
            self._tick.stop()
            if result is not None:
                self.started = time.monotonic() - result.duration
        self._update_elapsed()
        if result is not None and result.status == Status.FAILED and result.error:
            self.strip.failed = True
            self.strip.update()
            self.step.setTextColorRole(w.CRITICAL)
            if self.strip.current:
                self.step.setText(f"Failed at step {self.strip.current} of {self.strip.total}")
            copy = w.button("Copy error", "copy", on_click=lambda: self._copy_error(result))
            self.banner.addWidget(w.info_bar(w.SEV_ERROR, result.error.title, result.error.fix, copy))
        else:
            self.step.setTextColorRole(fluentqt.Label.TextColorRole.Default)
        if result is not None and result.status in (Status.DONE, Status.WARNING) and self.is_build:
            self.strip.finished = True
            self.strip.update()

    def _track(self, line: str) -> None:
        step = parse_step(line)
        if step:
            num = NUM_RE.match(line)
            if num:
                self._num_to_step[int(num.group(1))] = step[0]
            self.set_progress(*step)
        text = line.strip()
        cached = CACHED_RE.match(text)
        if cached and int(cached.group(1)) in self._num_to_step:
            self.strip.mark_cached(self._num_to_step[int(cached.group(1))])
        elif text == "---> Using cache" and self.strip.current:  # classic builder
            self.strip.mark_cached(self.strip.current)

    def append(self, line: str) -> None:
        self._track(line)
        self.log.append_line(line)

    def set_progress(self, current: int, total: int, text: str) -> None:
        self.strip.set_step(current, total)
        self.step.setText(f"Step {current} of {total}")
        self.step_text.setText(text)

    def _update_elapsed(self) -> None:
        self.elapsed.setText(fmt_elapsed(time.monotonic() - self.started))

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText("\n".join(self.log.text_lines()))

    def _copy_error(self, result: OpResult) -> None:
        err = result.error
        text = "\n".join(x for x in (err.title, err.fix, err.detail or "") if x)
        QGuiApplication.clipboard().setText(text)

    def _save(self) -> None:
        name = f"{(self.op.id if self.op else 'output').replace(':', '-')}.log"
        path, _ = QFileDialog.getSaveFileName(self, "Save log", name, "Log files (*.log *.txt)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(self.log.text_lines()) + "\n")


# --------------------------------------------------------------------------
# Review & apply
# --------------------------------------------------------------------------

class TaskRow(w.ElidedRow):
    def __init__(self, op: Op, show_output, parent=None):
        super().__init__("waiting", op.title, op.detail, parent)
        self.op = op
        self.duration = w.label("", FontRole.Caption, w.SECONDARY)
        self.output_btn = w.button("Show output", "output", w.SUBTLE, on_click=lambda: show_output(op))
        self.output_btn.setVisible(False)
        self.trailing.addWidget(self.output_btn)
        self.trailing.addWidget(self.duration)
        self.progress = None
        if op.id == "docker:build":
            self.bar = w.FillBar(minimum=0, maximum=1, value=0)
            self.step_label = w.label("", FontRole.Caption, w.SECONDARY)
            self.progress = w.widget_of(w.hbox(self.bar, self.step_label, spacing=12, margins=(76, 0, 16, 8)))
            self.progress.setVisible(False)
        # What is saved is the point of the Save settings task, so it stays visible.
        self.default_caption = "Recreates the container" if op.destructive else \
            op.detail if op.id == settings_mod.OP_ID else None
        self.set_caption(self.default_caption)

    def set_status(self, status: str) -> None:
        self.status.set_status(status)
        self.title.setTextColorRole(w.TERTIARY if status in ("waiting", "blocked") else
                                    fluentqt.Label.TextColorRole.Default)


class ReviewApplyView(QWidget):
    """Planned changes and their live state. The parent owns the footer buttons."""

    actions_changed = Signal()
    finished = Signal(bool)  # success

    def __init__(self, model: SetupModel, parent=None):
        super().__init__(parent)
        self.model = model
        self.state = "idle"
        self.ops: list[Op] = []
        self.rows: dict[str, TaskRow] = {}
        self.results: dict[str, OpResult] = {}
        self.outputs: dict[str, list[str]] = {}
        self.started: dict[str, float] = {}
        self.progress: dict[str, tuple[int, int, str]] = {}
        self.groups: dict[str, w.GroupCard] = {}
        self.notice: tuple | None = None
        self._retry_after_plan = False
        self._saving: dict | None = None  # settings the Save settings task writes
        self._bridge: Bridge | None = None

        self.stack = QStackedWidget()
        self.page = w.Page("Review & apply")
        self.bar = w.FillBar(minimum=0, maximum=1, value=0)
        self.count = w.label("", FontRole.Body, w.SECONDARY)
        self.page.add(w.hbox(self.bar, self.count, spacing=12))
        self.banner = QVBoxLayout()
        self.banner.setContentsMargins(0, 0, 0, 0)
        self.page.add(self.banner)
        self.group_box = QVBoxLayout()
        self.group_box.setSpacing(12)
        self.page.add(self.group_box)
        self.page.finish()
        self.output = OutputView()
        self.output.back.connect(lambda: self.stack.setCurrentWidget(self.page))
        self.output.stop_requested.connect(self.stop)
        self.stack.addWidget(self.page)
        self.stack.addWidget(self.output)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.stack)

    # ---------------------------------------------------------------- footer
    @property
    def primary_text(self) -> str:
        return {"failed": "Retry", "done": "Finish", "empty": "Finish"}.get(self.state, "Apply")

    @property
    def primary_enabled(self) -> bool:
        return self.state in ("ready", "failed", "done", "empty")

    @property
    def busy(self) -> bool:
        return self.state in ("planning", "running")

    def _set_state(self, state: str) -> None:
        self.state = state
        self.actions_changed.emit()

    # ---------------------------------------------------------------- plan
    def plan(self, retry: bool = False, notice: tuple | None = None) -> None:
        if self.state == "running":
            return
        if notice is not None:
            self.notice = notice
        self._retry_after_plan = retry
        self._set_state("planning")
        self.stack.setCurrentWidget(self.page)
        self._show_banner(None)
        w.clear_layout(self.group_box)
        self.group_box.addLayout(w.hbox(w.StatusIcon("running", 20), w.label("Checking what needs to change…"),
                                        "stretch", spacing=12))
        m = self.model
        ctx = m.context()
        pending = m.pending_keys()
        save = m.unsaved()
        snapshot = copy.deepcopy(m.overrides)
        effective = copy.deepcopy(m.effective)

        def work():
            ops = build_plan(ctx)
            if save:
                ops.insert(0, settings_mod.save_op(m.paths, effective, pending))
            return ops

        self._saving = snapshot if save else None
        run_async(work, self._planned, self._crashed)

    def _crashed(self, trace: str) -> None:
        was_running = self.state == "running"
        w.clear_layout(self.group_box)
        message = trace.strip().splitlines()[-1]
        self._show_banner((w.SEV_ERROR, "Something went wrong", message))
        self._set_state("failed")
        if was_running:
            self.model.update_run(self, state="failed", task="Something went wrong", seen=self.isVisible())
            self.finished.emit(False)

    def _planned(self, ops) -> None:
        self.ops = list(ops)
        self.results.clear()
        self.outputs.clear()
        self.progress.clear()
        self._build_groups()
        if not self.ops:
            self._show_banner((w.SEV_SUCCESS, "Everything matches your settings", "Nothing to change."))
            self._set_state("empty")
            return
        self._show_banner(self.notice)
        self._update_progress()
        self._set_state("ready")
        if self._retry_after_plan:
            self._retry_after_plan = False
            self.apply()

    def _build_groups(self) -> None:
        w.clear_layout(self.group_box)
        self.rows.clear()
        self.groups.clear()
        for group in GROUPS:
            ops = [op for op in self.ops if op.group == group]
            if not ops:
                continue
            card = w.GroupCard(GROUP_ICONS[group], group)
            for op in ops:
                row = TaskRow(op, self._show_output)
                if op.destructive:
                    row.set_status("warning")
                card.rows.addWidget(row)
                if row.progress is not None:
                    card.rows.addWidget(row.progress)
                self.rows[op.id] = row
            card.set_counts({"waiting": len(ops)})
            self.groups[group] = card
            self.group_box.addWidget(card)

    # ---------------------------------------------------------------- apply
    def apply(self) -> None:
        if not self.ops or self.state == "running":
            return
        if self.model.applying:
            self._show_banner((w.SEV_WARNING, "Another apply is running", "Wait for it to finish, then apply."))
            return
        self._set_state("running")
        self.model.recovery = None
        self.model.update_run(self, state="running", total=len(self.ops), done=0, task=None, seen=False)
        self._show_banner(None)
        for row in self.rows.values():
            row.set_status("waiting")
            row.set_caption(row.default_caption)
            row.output_btn.setVisible(False)
            row.duration.setText("")
        bridge = Bridge()
        bridge.op_started.connect(self._op_started)
        bridge.op_output.connect(self._op_output)
        bridge.op_progress.connect(self._op_progress)
        bridge.op_finished.connect(self._op_finished)
        self._bridge = bridge
        ctx = self.model.context()
        ops = self.ops

        def work():
            try:
                return apply(ops, ctx, BridgeListener(bridge))
            except ApplyBusy as busy:
                return busy

        run_async(work, self._applied, self._crashed)

    def retry(self) -> None:
        self.plan(retry=True)

    def run_ops(self, ops: list[Op]) -> None:
        """Apply a fixed list of tasks (Rebuild image), without saving pending settings."""
        if self.state == "running":
            return
        self._saving = None
        self._planned(ops)
        self.apply()

    def stop(self) -> None:
        if self.state == "running":
            self.model.update_run(self, state="stopping")
            self.model.runner.cancel()

    def showEvent(self, event):
        super().showEvent(event)
        if self.model.run is not None and self.model.run.view is self:
            self.model.mark_run_seen()

    def _op_started(self, op: Op) -> None:
        if self.model.run is not None and self.model.run.state == "running":
            self.model.update_run(self, task=op.title)
        self.started[op.id] = time.monotonic()
        self.outputs[op.id] = []
        row = self.rows.get(op.id)
        if row:
            row.set_status("running")
            row.output_btn.setVisible(op.id == "docker:build")
            if row.progress is not None:
                row.progress.setVisible(True)
        self._expand_for(op.group)
        self._update_counts()
        if self.stack.currentWidget() is self.output and self.output.op and self.output.op.id != op.id:
            pass

    def _op_output(self, op: Op, line: str) -> None:
        self.outputs.setdefault(op.id, []).append(line)
        if self.stack.currentWidget() is self.output and self.output.op and self.output.op.id == op.id:
            self.output.append(line)

    def _op_progress(self, op: Op, current: int, total: int, text: str) -> None:
        self.progress[op.id] = (current, total, text)
        row = self.rows.get(op.id)
        if row and row.progress is not None:
            row.bar.setMaximum(total)
            row.bar.setValue(current - 0.5)
            row.step_label.setText(f"{current} / {total}")
        if self.stack.currentWidget() is self.output and self.output.op and self.output.op.id == op.id:
            self.output.set_progress(current, total, text)

    def _op_finished(self, result: OpResult) -> None:
        op = result.op
        self.results[op.id] = result
        if op.id == settings_mod.OP_ID and result.status == Status.DONE and self._saving is not None:
            self.model.mark_saved(self._saving)
            self._saving = None
        row = self.rows.get(op.id)
        if row:
            row.set_status(result.status.value)
            if result.status == Status.FAILED and result.error:
                row.set_caption(result.error.title)
                row.setToolTip(result.error.fix)
                row.output_btn.setVisible(bool(self.outputs.get(op.id)))
            elif result.status == Status.WARNING:
                row.set_caption(result.warning)
            elif result.status == Status.BLOCKED:
                row.set_caption("Blocked")
            else:
                row.set_caption(None if op.destructive else row.default_caption)
                row.output_btn.setVisible(op.id == "docker:build" and bool(self.outputs.get(op.id)))
            if result.status in (Status.DONE, Status.WARNING, Status.FAILED):
                row.duration.setText(fmt_elapsed(result.duration))
            if row.progress is not None:
                row.progress.setVisible(result.status == Status.FAILED or op.id in self.progress)
                if result.status == Status.FAILED:
                    row.bar.setShowError(True)
                elif result.status in (Status.DONE, Status.WARNING):
                    row.bar.setValue(row.bar.maximum())
        if self.stack.currentWidget() is self.output and self.output.op and self.output.op.id == op.id:
            self.output.set_result(result)
        self._update_counts()
        self._update_progress()
        done = sum(1 for r in self.results.values() if r.status in (Status.DONE, Status.WARNING))
        self.model.update_run(self, done=done)

    def _applied(self, results) -> None:
        self.notice = None
        if isinstance(results, ApplyBusy):
            self._show_banner((w.SEV_WARNING, results.error.title, results.error.fix))
            self._set_state("failed")
            self.model.update_run(self, state="failed", task=results.error.title, seen=self.isVisible())
            self.finished.emit(False)
            return
        failed = [r for r in results if r.status == Status.FAILED]
        self.model.rescan_clones()
        if failed:
            err = failed[0].error
            if err and err.id == "cancelled":
                self._show_banner((w.SEV_WARNING, "Stopped", "Finished tasks are kept. Retry to continue."))
            else:
                self._show_banner((w.SEV_ERROR, "Setup stopped", "Finished tasks are kept. Fix the problem, then retry."))
            self.bar.setShowError(True)
            self._set_state("failed")
            self.model.update_run(self, state="failed", task=err.title if err else None, seen=self.isVisible())
            self.finished.emit(False)
        else:
            self._show_banner((w.SEV_SUCCESS, "All set", "Your environment is ready."))
            self.bar.setShowError(False)
            self._set_state("done")
            self.model.update_run(self, state="done", task=None, seen=self.isVisible())
            self.finished.emit(True)
        self._update_counts()

    # ---------------------------------------------------------------- helpers
    def _show_output(self, op: Op) -> None:
        self.output.open(op, self.outputs.get(op.id, []), self.results.get(op.id),
                         self.started.get(op.id), self.progress.get(op.id))
        self.stack.setCurrentWidget(self.output)

    def _show_banner(self, spec: tuple | None) -> None:
        w.clear_layout(self.banner)
        if spec:
            self.banner.addWidget(w.info_bar(*spec))

    def _expand_for(self, active_group: str) -> None:
        for group, card in self.groups.items():
            ops = [op for op in self.ops if op.group == group]
            statuses = [self.results[o.id].status for o in ops if o.id in self.results]
            has_error = any(s == Status.FAILED for s in statuses)
            all_done = len(statuses) == len(ops) and all(s in (Status.DONE, Status.WARNING) for s in statuses)
            if card.user_toggled:
                continue
            card.set_expanded(group == active_group or has_error or not (all_done or self.state == "running"))

    def _update_counts(self) -> None:
        for group, card in self.groups.items():
            counts: dict[str, int] = {}
            for op in self.ops:
                if op.group != group:
                    continue
                r = self.results.get(op.id)
                status = r.status.value if r else ("running" if op.id in self.started and op.id not in self.results
                                                    else "waiting")
                if status == "running":
                    continue
                counts[status] = counts.get(status, 0) + 1
            card.set_counts(counts)
            if self.state in ("done", "failed") and not card.user_toggled:
                has_error = counts.get("failed")
                card.set_expanded(bool(has_error))

    def _update_progress(self) -> None:
        total = len(self.ops)
        done = sum(1 for r in self.results.values() if r.status in (Status.DONE, Status.WARNING))
        self.bar.setMaximum(max(total, 1))
        self.bar.setValue(done)
        self.bar.setShowError(any(r.status == Status.FAILED for r in self.results.values()))
        self.count.setText(f"{done} of {total}")
