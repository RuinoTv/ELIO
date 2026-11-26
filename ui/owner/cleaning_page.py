"""Owner cleaning tasks, assignments and room history in the shared workspace."""

from PySide6.QtCore import QDate, QTime, Qt, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QHeaderView, QMessageBox, QVBoxLayout
from localization.widgets import QCheckBox, QComboBox, QDateEdit, QDialog, QFormLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QTimeEdit, QWidget

from localization import tr
from services.owner_cleaning_service import (
    CLEANING_STATUSES, CLEANING_TYPES, OwnerCleaningError, OwnerCleaningService,
)
from services.permissions import AuthorizationError
from ui.employee.rooms_page import _fill_row, _table
from ui.theme import themed


_FORM_STYLE = themed("""
    QPlainTextEdit, QTimeEdit { background: @SURFACE_2@; color: @TEXT@;
        border: 1px solid @BORDER@; padding: 5px; selection-background-color: @SELECTED@; }
    QPlainTextEdit:focus, QTimeEdit:focus { border-color: @GOLD@; }
    QTimeEdit:disabled { background: @DISABLED_BG@; color: @DISABLED_TEXT@; }
""")


def _label(text, name=""):
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setText(text)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


def _date(field):
    if not field.hasAcceptableInput() or not field.date().isValid():
        raise OwnerCleaningError("owner_cleaning_invalid")
    return field.date().toPython()


def _values(task):
    return (
        task.task_id, task.room_number, task.employee_name, task.scheduled_on.strftime("%d.%m.%Y"),
        task.start_time.strftime("%H:%M") if task.start_time else "—",
        task.end_time.strftime("%H:%M") if task.end_time else "—",
        tr("owner_cleaning_type_" + task.kind), tr("owner_cleaning_status_" + task.status), task.notes or "—",
    )


HEADERS = ("owner_cleaning_id", "booking_room", "owner_cleaning_employee", "owner_cleaning_date",
           "owner_cleaning_start_time", "owner_cleaning_end_time", "owner_cleaning_type",
           "owner_cleaning_status", "owner_cleaning_notes")


class CleaningTaskDialog(QDialog):
    def __init__(self, task, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("owner_cleaning_details"))
        self.setStyleSheet(_FORM_STYLE)
        self.resize(720, 600)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(14)
        layout.addWidget(_label(tr("owner_cleaning_details"), "workspaceHeading"))
        form = QFormLayout()
        form.setVerticalSpacing(10)
        for key, value in zip(HEADERS[:-1], _values(task)[:-1], strict=True):
            form.addRow(tr(key), _label(str(value)))
        form.addRow(tr("room_status"), _label(tr("room_status_" + task.room_status)))
        layout.addLayout(form)
        layout.addWidget(_label(tr("owner_cleaning_notes"), "shellSection"))
        notes = QPlainTextEdit()
        notes.setReadOnly(True)
        notes.setPlainText(task.notes or "—")
        layout.addWidget(notes, 1)
        close = QPushButton(tr("close"))
        close.clicked.connect(self.accept)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)


class CleaningEditDialog(QDialog):
    access_revoked = Signal()

    def __init__(self, actor, service, choices, parent=None, task=None):
        super().__init__(parent)
        self.actor, self.service, self.task = actor, service, task
        self.task_id = None
        self._submitting = False
        self._revoked = False
        title = "owner_cleaning_assign" if task else "owner_cleaning_create"
        self.setWindowTitle(tr(title))
        self.setStyleSheet(_FORM_STYLE)
        self.setMinimumWidth(540)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)
        layout.addWidget(_label(tr(title), "workspaceHeading"))
        layout.addWidget(_label(tr("owner_cleaning_assignment_hint"), "workspaceMuted"))
        form = QFormLayout()
        form.setVerticalSpacing(12)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        rooms, employees = choices
        self.employee = QComboBox()
        for employee_id, name in employees:
            self.employee.addItem(name, employee_id)
        if task:
            self.employee.setCurrentIndex(self.employee.findData(task.employee_id))
            if self.employee.currentIndex() < 0 and employees:
                self.employee.setCurrentIndex(0)
            form.addRow(tr("booking_room"), _label(task.room_number))
        else:
            self.room = QComboBox()
            for room_id, number, status in rooms:
                self.room.addItem(tr("label_separator", left=number, right=tr('room_status_' + status)), room_id)
            form.addRow(tr("booking_room"), self.room)
        form.addRow(tr("owner_cleaning_employee"), self.employee)
        if not task:
            self.scheduled = QDateEdit(QDate.currentDate())
            self.scheduled.setCalendarPopup(True)
            self.scheduled.setDisplayFormat("dd.MM.yyyy")
            form.addRow(tr("owner_cleaning_date"), self.scheduled)
            self.kind = QComboBox()
            for kind in CLEANING_TYPES:
                self.kind.addItem(tr("owner_cleaning_type_" + kind), kind)
            form.addRow(tr("owner_cleaning_type"), self.kind)
            self.use_time = QCheckBox(tr("owner_cleaning_optional_time"))
            self.start_time = QTimeEdit(QTime.currentTime())
            self.start_time.setDisplayFormat("HH:mm")
            self.start_time.setEnabled(False)
            self.use_time.toggled.connect(self.start_time.setEnabled)
            form.addRow(self.use_time)
            form.addRow(tr("owner_cleaning_start_time"), self.start_time)
            self.notes = QPlainTextEdit()
            self.notes.setMaximumHeight(110)
            form.addRow(tr("owner_cleaning_comment"), self.notes)
        layout.addLayout(form)
        self.error = _label("", "workspaceMuted")
        self.error.hide()
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = QPushButton(tr("guest_cancel"))
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.save = QPushButton(tr("owner_cleaning_save"))
        self.save.setObjectName("workspacePrimary")
        self.save.clicked.connect(self.submit)
        self.save.setEnabled(bool(employees) and (task is not None or bool(rooms)))
        actions.addWidget(self.save)
        layout.addLayout(actions)
        if not self.save.isEnabled():
            self.error.setText(tr("owner_cleaning_no_choices"))
            self.error.show()

    def submit(self):
        if self._submitting or self._revoked or self.task_id is not None:
            return
        self._submitting = True
        self.save.setEnabled(False)
        self.error.hide()
        try:
            if self.task:
                self.service.assign(actor=self.actor, task_id=self.task.task_id, employee_id=self.employee.currentData())
                self.task_id = self.task.task_id
            else:
                self.task_id = self.service.create_task(
                    actor=self.actor, room_id=self.room.currentData(), employee_id=self.employee.currentData(),
                    scheduled_on=_date(self.scheduled), kind=self.kind.currentData(),
                    start_time=self.start_time.time().toPython() if self.use_time.isChecked() else None,
                    notes=self.notes.toPlainText(),
                )
        except AuthorizationError:
            self._revoked = True
            self.reject()
            self.access_revoked.emit()
        except OwnerCleaningError as error:
            self.error.setText(tr(str(error)))
            self.error.show()
        else:
            self.accept()
        finally:
            self._submitting = False
            if self.task_id is None and not self._revoked:
                self.save.setEnabled(True)


class OwnerCleaningPage(QWidget):
    access_revoked = Signal()
    _SORT = {0: "id", 1: "room", 2: "employee", 3: "date", 4: "start", 5: "end", 6: "type", 7: "status"}

    def __init__(self, actor, service=None, *, room_id=None, room_number=None):
        super().__init__()
        self.actor = actor
        self.service = service if service is not None else OwnerCleaningService()
        self.room_id = room_id
        self._tasks = ()
        self._page, self._more, self._loading = 0, False, False
        self._sort, self._descending = "date", True
        self._operating = False
        root = QVBoxLayout(self)
        root.setContentsMargins(38, 30, 38, 24)
        root.setSpacing(14)
        title = tr("owner_cleaning_room_history", room=room_number) if room_id else tr("owner_cleaning_title")
        heading = QHBoxLayout()
        heading.addWidget(_label(title, "workspaceHeading"), 1)
        if room_id is None:
            self.create_button = QPushButton(tr("owner_cleaning_create"))
            self.create_button.setObjectName("workspacePrimary")
            self.create_button.clicked.connect(self.create_task)
            heading.addWidget(self.create_button)
        root.addLayout(heading)
        filters = QGridLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("owner_cleaning_search"))
        self.search.setMaxLength(120)
        self.search.setClearButtonEnabled(True)
        self.search.returnPressed.connect(self.apply_filters)
        filters.addWidget(self.search, 0, 0, 1, 2)
        self.status = QComboBox()
        self.kind = QComboBox()
        for combo, values, prefix in ((self.status, CLEANING_STATUSES, "owner_cleaning_status_"),
                                      (self.kind, CLEANING_TYPES, "owner_cleaning_type_")):
            combo.addItem(tr("owner_cleaning_all_statuses" if combo is self.status else "owner_cleaning_all_types"), None)
            for value in values:
                combo.addItem(tr(prefix + value), value)
        self.status.setAccessibleName(tr("owner_cleaning_status"))
        self.kind.setAccessibleName(tr("owner_cleaning_type"))
        filters.addWidget(self.status, 0, 2, 1, 2)
        filters.addWidget(self.kind, 0, 4, 1, 2)
        self.use_dates = QCheckBox(tr("owner_cleaning_dates"))
        self.start = QDateEdit(QDate.currentDate().addDays(-30))
        self.end = QDateEdit(QDate.currentDate())
        filters.addWidget(self.use_dates, 1, 0)
        for column, field in ((1, self.start), (2, self.end)):
            field.setDisplayFormat("dd.MM.yyyy")
            field.setCalendarPopup(True)
            field.setEnabled(False)
            self.use_dates.toggled.connect(field.setEnabled)
            filters.addWidget(field, 1, column)
        apply = QPushButton(tr("owner_cleaning_apply"))
        apply.clicked.connect(self.apply_filters)
        filters.addWidget(apply, 1, 4)
        refresh = QPushButton(tr("refresh"))
        refresh.clicked.connect(self.reload)
        filters.addWidget(refresh, 1, 5)
        filters.setColumnStretch(0, 1)
        root.addLayout(filters)
        actions = QGridLayout()
        self.details_button = QPushButton(tr("owner_cleaning_details"))
        self.details_button.clicked.connect(self.open_details)
        actions.addWidget(self.details_button, 0, 0)
        self.action_buttons = {}
        if room_id is None:
            self.assign_button = QPushButton(tr("owner_cleaning_assign"))
            self.assign_button.clicked.connect(self.assign_task)
            actions.addWidget(self.assign_button, 0, 1)
            for column, (target, key) in enumerate((("in_progress", "owner_cleaning_begin"), ("completed", "owner_cleaning_finish"),
                                                    ("cancelled", "owner_cleaning_cancel"))):
                button = QPushButton(tr(key))
                button.clicked.connect(lambda _checked=False, value=target: self.change_status(value))
                self.action_buttons[target] = button
                actions.addWidget(button, 1, column)
            self.history_button = QPushButton(tr("owner_cleaning_history"))
            self.history_button.clicked.connect(self.open_history)
            actions.addWidget(self.history_button, 0, 2)
        actions.setColumnStretch(3, 1)
        root.addLayout(actions)
        self.table = _table(HEADERS)
        header = self.table.horizontalHeader()
        for column in range(9):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        header.setMinimumSectionSize(65)
        header.setSortIndicatorShown(True)
        header.setSortIndicator(3, Qt.SortOrder.DescendingOrder)
        header.sectionClicked.connect(self.sort_by_column)
        self.table.itemSelectionChanged.connect(self._selection)
        self.table.cellDoubleClicked.connect(lambda *_: self.open_details())
        root.addWidget(self.table, 1)
        footer = QHBoxLayout()
        self.message = _label("", "workspaceMuted")
        footer.addWidget(self.message, 1)
        self.page_label = QLabel()
        footer.addWidget(self.page_label)
        self.previous, self.next = QPushButton(tr("guest_previous")), QPushButton(tr("guest_next"))
        self.previous.clicked.connect(lambda: self._load(max(0, self._page - 1)))
        self.next.clicked.connect(lambda: self._load(self._page + 1) if self._more else None)
        footer.addWidget(self.previous)
        footer.addWidget(self.next)
        root.addLayout(footer)
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        self._selection()

    def _selected(self):
        row = self.table.currentRow()
        return self._tasks[row] if self.table.selectedItems() and 0 <= row < len(self._tasks) else None

    def _selection(self):
        task = self._selected()
        enabled = task is not None and not self._operating
        self.details_button.setEnabled(enabled)
        if self.room_id is None:
            self.assign_button.setEnabled(enabled and task.status == "scheduled")
            self.history_button.setEnabled(enabled)
        for target, button in self.action_buttons.items():
            expected = "in_progress" if target == "completed" else "scheduled"
            button.setEnabled(enabled and task.status == expected)

    def apply_filters(self):
        self._load(0)

    def reload(self):
        return self._load(self._page)

    def sort_by_column(self, column):
        if column not in self._SORT:
            return
        value = self._SORT[column]
        self._descending = not self._descending if value == self._sort else False
        self._sort = value
        self.table.horizontalHeader().setSortIndicator(
            column, Qt.SortOrder.DescendingOrder if self._descending else Qt.SortOrder.AscendingOrder,
        )
        self._load(0)

    def _load(self, page):
        if self._loading:
            return False
        self._loading = True
        self._tasks = ()
        self.table.setRowCount(0)
        self._selection()
        self.message.setText(tr("owner_section_loading"))
        self.message.repaint()
        self.table.setEnabled(False)
        self.setCursor(Qt.CursorShape.WaitCursor)
        try:
            tasks, more = self.service.list_tasks(
                actor=self.actor, search=self.search.text(), status=self.status.currentData(), kind=self.kind.currentData(),
                start=_date(self.start) if self.use_dates.isChecked() else None,
                end=_date(self.end) if self.use_dates.isChecked() else None,
                room_id=self.room_id, sort_by=self._sort, descending=self._descending, page=page,
            )
            self._tasks, self._more, self._page = tasks, more, page
            self.table.setRowCount(len(tasks))
            for row, task in enumerate(tasks):
                values = _values(task)
                _fill_row(self.table, row, (*values[:-1], values[-1].splitlines()[0][:100]))
                self.table.item(row, 8).setToolTip(task.notes or "")
            self.message.setText("" if tasks else tr("owner_cleaning_empty"))
            self.page_label.setText(tr("guest_page", number=page + 1))
            self.previous.setEnabled(page > 0)
            self.next.setEnabled(more)
            return True
        except AuthorizationError:
            self.access_revoked.emit()
        except OwnerCleaningError as error:
            self.message.setText(tr(str(error)))
        finally:
            self.table.setEnabled(True)
            self.unsetCursor()
            self._loading = False
        self._more = False
        self.next.setEnabled(False)
        return False

    def _details(self):
        task = self._selected()
        if task is None:
            return None
        try:
            current = self.service.get_details(actor=self.actor, task_id=task.task_id)
            if current is None:
                raise OwnerCleaningError("owner_cleaning_missing")
            return current
        except AuthorizationError:
            self.access_revoked.emit()
        except OwnerCleaningError as error:
            self.message.setText(tr(str(error)))
        return None

    def open_details(self):
        task = self._details()
        if task:
            dialog = CleaningTaskDialog(task, self)
            dialog.exec()
            dialog.deleteLater()

    def _edit(self, task=None):
        try:
            choices = self.service.choices(actor=self.actor)
        except AuthorizationError:
            self.access_revoked.emit()
            return
        except OwnerCleaningError as error:
            self.message.setText(tr(str(error)))
            return
        dialog = CleaningEditDialog(self.actor, self.service, choices, self, task)
        dialog.access_revoked.connect(self.access_revoked.emit)
        result = dialog.exec()
        task_id = dialog.task_id
        dialog.deleteLater()
        if result == QDialog.DialogCode.Accepted:
            if self.reload():
                self.message.setText(tr("owner_cleaning_assigned") if task else tr("owner_cleaning_created", task_id=task_id))
            else:
                self.message.setText(tr("owner_cleaning_refresh_failed"))

    def create_task(self):
        self._edit()

    def assign_task(self):
        task = self._details()
        if task:
            self._edit(task)

    def change_status(self, target):
        task = self._selected()
        if task is None or self._operating:
            return
        self._operating = True
        self._selection()
        try:
            answer = QMessageBox.question(
                self, tr("nav_cleaning"), tr("owner_cleaning_confirm", task_id=task.task_id,
                                             room=task.room_number, action=tr({
                                                 "in_progress": "owner_cleaning_begin",
                                                 "completed": "owner_cleaning_finish",
                                                 "cancelled": "owner_cleaning_cancel",
                                             }[target])),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            self.service.transition(actor=self.actor, task_id=task.task_id, target=target)
            if self.reload():
                self.message.setText(tr("owner_cleaning_updated"))
            else:
                self.message.setText(tr("owner_cleaning_refresh_failed"))
        except AuthorizationError:
            self.access_revoked.emit()
        except OwnerCleaningError as error:
            self.message.setText(tr(str(error)))
        finally:
            self._operating = False
            self._selection()

    def open_history(self):
        task = self._selected()
        if task is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("owner_cleaning_room_history", room=task.room_number))
        dialog.resize(1160, 650)
        layout = QVBoxLayout(dialog)
        history = OwnerCleaningPage(self.actor, self.service, room_id=task.room_id, room_number=task.room_number)
        history.access_revoked.connect(dialog.reject)
        history.access_revoked.connect(self.access_revoked.emit)
        layout.addWidget(history)
        close = QPushButton(tr("close"))
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        if history.reload():
            dialog.exec()
        dialog.deleteLater()
