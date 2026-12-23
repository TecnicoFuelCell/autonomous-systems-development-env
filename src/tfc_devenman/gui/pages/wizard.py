"""First-run wizard: Workspace, Docker, Shortcuts, Review & apply."""

from __future__ import annotations

import fluentqt
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from tfc_devenman.gui import widgets as w
from tfc_devenman.gui.model import SetupModel
from tfc_devenman.gui.pages.forms import DockerForm, ShortcutsForm, WorkspaceForm
from tfc_devenman.gui.pages.review import ReviewApplyView

STEPS = ["Workspace", "Docker", "Shortcuts", "Review & apply"]
REVIEW = 3


class WizardPage(QWidget):
    finished = Signal()
    cancelled = Signal()

    def __init__(self, model: SetupModel, parent=None):
        super().__init__(parent)
        self.model = model
        self.step = 0
        self.imported = False

        rail = QWidget()
        rail.setFixedWidth(232)
        self.stepper = fluentqt.Stepper(orientation=Qt.Vertical)
        for title in STEPS:
            self.stepper.addItem(fluentqt.StepperItem(title))
        self.stepper.setAnimationEnabled(False)
        self.stepper.stepRequested.connect(self._step_requested)
        rail.setLayout(w.vbox(self.stepper, "stretch", margins=(20, 24, 16, 20)))

        self.pages = QStackedWidget()
        for title, form_cls in (("Workspace", WorkspaceForm), ("Docker", DockerForm), ("Shortcuts", ShortcutsForm)):
            page = w.Page(title)
            page.add(form_cls(model))
            page.finish()
            self.pages.addWidget(page)
        self.review = ReviewApplyView(model)
        self.review.actions_changed.connect(self._update)
        self.pages.addWidget(self.review)

        self.cancel = w.button("Cancel", on_click=self._cancel)
        self.skip = w.button("Skip to Review", "chevron_down", w.SUBTLE, on_click=lambda: self.go(REVIEW))
        self.back = w.button("Back", on_click=lambda: self.go(self.step - 1))
        self.primary = w.button("Next", style=w.ACCENT, on_click=self._primary)
        footer = w.widget_of(w.hbox(self.cancel, self.skip, "stretch", self.back, self.primary,
                                    spacing=8, margins=(24, 12, 24, 16)))

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(self.pages, 1)
        col.addWidget(fluentqt.Divider(Qt.Horizontal))
        col.addWidget(footer)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(rail)
        root.addWidget(fluentqt.Divider(Qt.Vertical))
        root.addLayout(col, 1)
        model.changed.connect(self._update)

    # ---------------------------------------------------------------- navigation
    def start_at(self, step: int, imported: bool = False, notice: tuple | None = None) -> None:
        self.imported = imported
        self._notice = notice
        self.go(step)

    def go(self, step: int) -> None:
        step = max(0, min(REVIEW, step))
        self.step = step
        self.pages.setCurrentIndex(step)
        self.stepper.setCurrentIndex(step)
        self.model.save_wizard_step(min(step, 2))
        if step == REVIEW:
            self.review.plan(notice=getattr(self, "_notice", None))
            self._notice = None
        self._update()

    def _first_invalid(self) -> int | None:
        return next((i for i in range(REVIEW) if self.model.step_has_errors(i)), None)

    def _step_requested(self, index: int) -> None:
        if self.review.busy:
            return
        if index <= self.step:
            self.go(index)
            return
        invalid = self._first_invalid()
        if invalid is not None and invalid < index:
            self.go(invalid)
        else:
            self.go(index)

    def _primary(self) -> None:
        if self.step < REVIEW:
            self.go(self.step + 1)
            return
        state = self.review.state
        if state == "ready":
            self.model.save()
            self.review.apply()
        elif state == "failed":
            self.review.retry()
        elif state in ("done", "empty"):
            self.model.save()
            self.finished.emit()

    def _cancel(self) -> None:
        if self.review.busy:
            dialog = fluentqt.ContentDialog(self)
            dialog.setTitle("Stop the setup?")
            dialog.setContent(w.label("The running task stops. Finished tasks are kept.", wrap=True))
            dialog.setPrimaryButtonText("Stop")
            dialog.setCloseButtonText("Keep going")
            dialog.primaryButtonClicked.connect(self.review.stop)
            dialog.open()
            return
        self.model.save_draft()
        self.cancelled.emit()

    # ---------------------------------------------------------------- state
    def _update(self) -> None:
        m = self.model
        for i in range(REVIEW):
            if m.step_has_errors(i):
                state = fluentqt.Stepper.State.Error
            elif i < self.step:
                state = fluentqt.Stepper.State.Completed
            else:
                state = fluentqt.Stepper.State.Pending
            self.stepper.setItemState(i, state)
        review_state = self.review.state
        self.stepper.setItemState(REVIEW, fluentqt.Stepper.State.Error if (self.step == REVIEW and review_state == "failed")
                                  else fluentqt.Stepper.State.Completed if review_state == "done"
                                  else fluentqt.Stepper.State.Pending)
        busy = self.step == REVIEW and self.review.busy
        self.back.setEnabled(self.step > 0 and not busy and review_state not in ("done",))
        self.skip.setVisible(self.imported and self.step < REVIEW)
        if self.step < REVIEW:
            has_errors = m.step_has_errors(self.step)
            self.primary.setText("Next")
            self.primary.setEnabled(not has_errors)
            self.primary.setToolTip("Fix the errors on this page to continue" if has_errors else "")
        else:
            blocked = self._first_invalid() is not None
            self.primary.setText(self.review.primary_text)
            self.primary.setEnabled(self.review.primary_enabled and not blocked)
            self.primary.setToolTip("Fix the errors in the earlier steps first" if blocked else "")
        self.cancel.setText("Stop" if busy else "Cancel")
        self.cancel.setVisible(not (self.step == REVIEW and review_state in ("done", "empty")))
