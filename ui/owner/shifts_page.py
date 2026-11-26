"""Owner shift schedule and transactional editing forms."""
from PySide6.QtCore import QDate, QTime, Qt, Signal
from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QGridLayout, QMessageBox, QHeaderView
from localization.widgets import QWidget, QDialog, QFormLayout, QComboBox, QDateEdit, QTimeEdit, QLineEdit, QPlainTextEdit, QPushButton, QCheckBox
from localization import tr, display_value
from services.owner_shift_service import OwnerShiftService, ShiftError, SHIFT_STATUSES, SHIFT_TYPES
from services.permissions import AuthorizationError
from ui.owner.cleaning_page import _label, _FORM_STYLE, _date
from ui.employee.rooms_page import _table, _fill_row
HEADERS = ('shift_id', 'shift_employee', 'shift_position', 'shift_date', 'shift_start', 'shift_end', 'shift_type', 'shift_area', 'shift_status', 'shift_notes')

def values(s):
    return (s.shift_id, s.employee_name, display_value(s.position), s.scheduled_on.strftime('%d.%m.%Y'), s.start_time.strftime('%H:%M'), s.end_time.strftime('%H:%M') + (' (+1)' if s.end_time < s.start_time else ''), tr('shift_type_' + s.kind), display_value(s.area), tr('shift_status_' + s.status), s.notes or '—')

class ShiftEditDialog(QDialog):
    access_revoked = Signal()

    def __init__(self, actor, service, choices, parent=None, shift=None):
        super().__init__(parent)
        self.actor, self.service, self.shift = (actor, service, shift)
        self._busy = False
        self.saved = False
        self.setWindowTitle(tr('shift_edit' if shift else 'shift_create'))
        self.setMinimumWidth(580)
        self.setStyleSheet(_FORM_STYLE)
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(14)
        root.addWidget(_label(tr('shift_edit' if shift else 'shift_create'), 'workspaceHeading'))
        root.addWidget(_label(tr('shift_hint'), 'workspaceMuted'))
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        employees, self.mapping = choices
        self.employees = {e[0]: e[2] for e in employees}
        self.employee = QComboBox()
        for eid, name, position in employees:
            self.employee.addItem(tr('employee_choice', name=name, position=display_value(position)), eid)
        self.day = QDateEdit(shift.scheduled_on if shift else QDate.currentDate())
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat('dd.MM.yyyy')
        self.start = QTimeEdit(shift.start_time if shift else QTime(9, 0))
        self.end = QTimeEdit(shift.end_time if shift else QTime(18, 0))
        for field in (self.start, self.end):
            field.setDisplayFormat('HH:mm')
        self.kind = QComboBox()
        for kind in SHIFT_TYPES:
            self.kind.addItem(tr('shift_type_' + kind), kind)
        self.area = QComboBox()
        self.employee.currentIndexChanged.connect(self.update_areas)
        self.area.currentIndexChanged.connect(self._update_save_availability)
        self.notes = QPlainTextEdit()
        self.notes.setMaximumHeight(110)
        for key, field in (('shift_employee', self.employee), ('shift_date', self.day), ('shift_start', self.start), ('shift_end', self.end), ('shift_type', self.kind), ('shift_area', self.area), ('shift_notes', self.notes)):
            form.addRow(tr(key), field)
        if shift:
            self.employee.setCurrentIndex(self.employee.findData(shift.employee_id))
            self.kind.setCurrentIndex(self.kind.findData(shift.kind))
            self.notes.setPlainText(shift.notes or '')
        self.update_areas()
        if shift:
            self.area.setCurrentIndex(self.area.findData(shift.area))
        root.addLayout(form)
        self.error = _label('', 'workspaceMuted')
        root.addWidget(self.error)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = QPushButton(tr('guest_cancel'))
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.save_button = QPushButton(tr('owner_cleaning_save'))
        self.save_button.clicked.connect(self.submit)
        actions.addWidget(self.save_button)
        root.addLayout(actions)
        self._update_save_availability()

    def update_areas(self):
        self.area.clear()
        position = self.employees.get(self.employee.currentData())
        for pos, area in self.mapping:
            if pos == position:
                self.area.addItem(display_value(area), area)
        self._update_save_availability()

    def _update_save_availability(self):
        # Employee/area signals also fire while the form is being constructed.
        if not hasattr(self, 'save_button'):
            return
        key = None
        if not self.employees:
            key = 'shift_no_employees'
        elif self.employee.currentData() not in self.employees or self.area.currentIndex() < 0:
            key = 'shift_no_areas'
        self.save_button.setEnabled(key is None and not self._busy and not self.saved)
        if key is not None:
            self.error.setText(tr(key))
        elif self.error.text() in (tr('shift_no_employees'), tr('shift_no_areas')):
            self.error.clear()

    def submit(self):
        if self._busy or self.saved or not self.save_button.isEnabled():
            return
        self._busy = True
        self.save_button.setEnabled(False)
        try:
            if not self.day.hasAcceptableInput():
                raise ShiftError('shift_invalid')
            self.service.save(actor=self.actor, shift_id=self.shift.shift_id if self.shift else None, employee_id=self.employee.currentData(), scheduled_on=self.day.date().toPython(), start_time=self.start.time().toPython(), end_time=self.end.time().toPython(), kind=self.kind.currentData(), area=self.area.currentData(), notes=self.notes.toPlainText())
            self.saved = True
            self.accept()
        except AuthorizationError:
            self.reject()
            self.access_revoked.emit()
        except ShiftError as error:
            self.error.setText(tr(str(error)))
        finally:
            self._busy = False
            self._update_save_availability()

class OwnerShiftsPage(QWidget):
    access_revoked = Signal()
    SORT = {0: 'id', 1: 'employee', 3: 'date', 4: 'start', 6: 'type', 8: 'status'}

    def __init__(self, actor, service=None):
        super().__init__()
        self.actor = actor
        self.service = service or OwnerShiftService()
        self.rows = ()
        self.page = 0
        self.more = False
        self.sort = 'date'
        self.desc = True
        self.busy = False
        root = QVBoxLayout(self)
        root.setContentsMargins(38, 30, 38, 24)
        root.setSpacing(14)
        heading = QHBoxLayout()
        heading.addWidget(_label(tr('shift_title'), 'workspaceHeading'), 1)
        create = QPushButton(tr('shift_create'))
        create.setObjectName('workspacePrimary')
        create.clicked.connect(lambda: self.edit())
        heading.addWidget(create)
        root.addLayout(heading)
        filters = QGridLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr('shift_search'))
        self.search.setMaxLength(120)
        self.search.returnPressed.connect(self.apply)
        filters.addWidget(self.search, 0, 0, 1, 2)
        self.status = QComboBox()
        self.kind = QComboBox()
        self.area = QComboBox()
        for combo, items, prefix, label in ((self.status, SHIFT_STATUSES, 'shift_status_', 'shift_status'), (self.kind, SHIFT_TYPES, 'shift_type_', 'shift_type')):
            combo.addItem(tr('label_separator', left=tr(label), right=tr('owner_cleaning_all')), None)
            for value in items:
                combo.addItem(tr(prefix + value), value)
        self.area.addItem(tr('label_separator', left=tr('shift_area'), right=tr('owner_cleaning_all')), None)
        for col, field in enumerate((self.status, self.kind, self.area), 2):
            filters.addWidget(field, 0, col)
        self.use_dates = QCheckBox(tr('owner_cleaning_dates'))
        filters.addWidget(self.use_dates, 1, 0)
        self.start = QDateEdit(QDate.currentDate().addDays(-30))
        self.end = QDateEdit(QDate.currentDate())
        for col, field in ((1, self.start), (2, self.end)):
            field.setCalendarPopup(True)
            field.setDisplayFormat('dd.MM.yyyy')
            field.setEnabled(False)
            self.use_dates.toggled.connect(field.setEnabled)
            filters.addWidget(field, 1, col)
        for col, key, callback in ((3, 'owner_cleaning_apply', self.apply), (4, 'refresh', self.reload)):
            button = QPushButton(tr(key))
            button.clicked.connect(callback)
            filters.addWidget(button, 1, col)
        filters.setColumnStretch(0, 1)
        root.addLayout(filters)
        actions = QHBoxLayout()
        self.buttons = {}
        for key, callback in (('shift_details', self.details), ('shift_edit', self.edit_selected), *((f'shift_status_{s}', lambda _=False, t=s: self.transition(t)) for s in ('completed', 'absent', 'cancelled'))):
            button = QPushButton(tr(key))
            button.clicked.connect(callback)
            actions.addWidget(button)
            self.buttons[key] = button
        actions.addStretch()
        root.addLayout(actions)
        self.table = _table(HEADERS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(9, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().sectionClicked.connect(self.sort_column)
        self.table.itemSelectionChanged.connect(self.selection)
        self.table.cellDoubleClicked.connect(lambda *_: self.details())
        root.addWidget(self.table, 1)
        footer = QHBoxLayout()
        self.message = _label('', 'workspaceMuted')
        footer.addWidget(self.message, 1)
        self.previous = QPushButton(tr('guest_previous'))
        self.next = QPushButton(tr('guest_next'))
        self.previous.clicked.connect(lambda: self.load(max(0, self.page - 1)))
        self.next.clicked.connect(lambda: self.load(self.page + 1) if self.more else None)
        footer.addWidget(self.previous)
        footer.addWidget(self.next)
        root.addLayout(footer)
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        self.selection()

    def selected(self):
        row = self.table.currentRow()
        return self.rows[row] if self.table.selectedItems() and 0 <= row < len(self.rows) else None

    def selection(self):
        row = self.selected()
        for key, button in self.buttons.items():
            button.setEnabled(row is not None and (key == 'shift_details' or row.status == 'scheduled'))

    def apply(self):
        self.load(0)

    def sort_column(self, col):
        if col not in self.SORT:
            return
        value = self.SORT[col]
        self.desc = not self.desc if value == self.sort else False
        self.sort = value
        self.table.horizontalHeader().setSortIndicator(col, Qt.SortOrder.DescendingOrder if self.desc else Qt.SortOrder.AscendingOrder)
        self.load(0)

    def reload(self):
        return self.load(self.page)

    def load(self, page):
        if self.busy:
            return False
        self.busy = True
        self.message.setText(tr('owner_section_loading'))
        self.message.repaint()
        self.setCursor(Qt.CursorShape.WaitCursor)
        self.table.setEnabled(False)
        self.rows = ()
        self.more = False
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        self.table.setRowCount(0)
        self.selection()
        try:
            _, mapping = self.service.choices(actor=self.actor)
            selected = self.area.currentData()
            self.area.clear()
            self.area.addItem(tr('label_separator', left=tr('shift_area'), right=tr('owner_cleaning_all')), None)
            for area in sorted({a for _, a in mapping}):
                self.area.addItem(display_value(area), area)
            self.area.setCurrentIndex(max(0, self.area.findData(selected)))
            if self.use_dates.isChecked() and any((not f.hasAcceptableInput() for f in (self.start, self.end))):
                raise ShiftError('shift_invalid')
            self.rows, self.more = self.service.list_shifts(actor=self.actor, search=self.search.text(), status=self.status.currentData(), kind=self.kind.currentData(), area=self.area.currentData(), start=self.start.date().toPython() if self.use_dates.isChecked() else None, end=self.end.date().toPython() if self.use_dates.isChecked() else None, sort_by=self.sort, descending=self.desc, page=page)
            self.page = page
            self.table.setRowCount(len(self.rows))
            for i, row in enumerate(self.rows):
                v = values(row)
                _fill_row(self.table, i, (*v[:-1], v[-1].splitlines()[0][:80]))
            self.previous.setEnabled(page > 0)
            self.next.setEnabled(self.more)
            self.message.setText(tr('guest_page', number=page + 1) if self.rows else tr('shift_empty'))
            return True
        except AuthorizationError:
            self.access_revoked.emit()
        except (ShiftError, ValueError) as error:
            self.message.setText(tr(str(error)))
        finally:
            self.busy = False
            self.table.setEnabled(True)
            self.unsetCursor()
        self.page = 0
        return False

    def current(self):
        row = self.selected()
        if not row:
            return None
        try:
            result = self.service.get_details(actor=self.actor, shift_id=row.shift_id)
            if result is None:
                raise ShiftError('shift_missing')
            return result
        except AuthorizationError:
            self.access_revoked.emit()
        except ShiftError as error:
            self.message.setText(tr(str(error)))

    def details(self):
        row = self.current()
        if not row:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr('shift_details'))
        dialog.resize(700, 600)
        dialog.setStyleSheet(_FORM_STYLE)
        root = QVBoxLayout(dialog)
        form = QFormLayout()
        for key, value in zip(HEADERS[:-1], values(row)[:-1]):
            form.addRow(tr(key), _label(str(value)))
        root.addLayout(form)
        notes = QPlainTextEdit()
        notes.setReadOnly(True)
        notes.setPlainText(row.notes or '—')
        root.addWidget(notes, 1)
        close = QPushButton(tr('close'))
        close.clicked.connect(dialog.accept)
        root.addWidget(close)
        dialog.exec()
        dialog.deleteLater()

    def edit_selected(self):
        row = self.current()
        if row:
            self.edit(row)

    def edit(self, row=None):
        try:
            dialog = ShiftEditDialog(self.actor, self.service, self.service.choices(actor=self.actor), self, row)
            dialog.access_revoked.connect(self.access_revoked.emit)
            result = dialog.exec()
            dialog.deleteLater()
            if result == QDialog.DialogCode.Accepted:
                self.message.setText(tr('shift_saved' if self.reload() else 'shift_refresh_failed'))
        except AuthorizationError:
            self.access_revoked.emit()
        except ShiftError as error:
            self.message.setText(tr(str(error)))

    def transition(self, target):
        row = self.selected()
        if not row or self.busy:
            return
        self.busy = True
        try:
            if QMessageBox.question(self, tr('nav_shifts'), tr('shift_confirm', shift_id=row.shift_id, action=tr('shift_status_' + target)), QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            self.service.transition(actor=self.actor, shift_id=row.shift_id, target=target)
            self.busy = False
            self.message.setText(tr('shift_updated' if self.reload() else 'shift_refresh_failed'))
        except AuthorizationError:
            self.access_revoked.emit()
        except ShiftError as error:
            self.message.setText(tr(str(error)))
        finally:
            self.busy = False
