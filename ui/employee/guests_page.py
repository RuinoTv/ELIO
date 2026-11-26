"""Reception guest directory, registration, and read-only details."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QVBoxLayout
from localization.widgets import QDialog, QFormLayout, QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QWidget

from localization import tr
from services.guest_service import BOOKING_HISTORY_LIMIT, GuestError, GuestService
from services.permissions import AuthorizationError
from ui.employee.guest_registration import GuestRegistrationDialog
from ui.theme import themed


def _table(headers: tuple[str, ...]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setObjectName("guestTable")
    table.setHorizontalHeaderLabels([tr(key) for key in headers])
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(38)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.setMouseTracking(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    table.setStyleSheet(themed("""
        QTableWidget#guestTable { selection-background-color: @SELECTED@; }
        QTableWidget#guestTable::item { border-bottom: 1px solid @BORDER@; padding: 5px; }
        QTableWidget#guestTable::item:hover:!selected { background: @HOVER@; }
    """))
    return table


def _set_row(table, row, values):
    for column, value in enumerate(values):
        item = QTableWidgetItem(str(value))
        if column == 0:
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        table.setItem(row, column, item)


class GuestsPage(QWidget):
    access_revoked = Signal()

    def __init__(self, actor, service=None, *, allow_registration=True):
        super().__init__()
        self.actor = actor
        self.service = service if service is not None else GuestService()
        self._allow_registration = allow_registration
        self._guests = ()
        self._cursors = [None]
        self._search = ""
        self._has_next = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(38, 30, 38, 24)
        layout.setSpacing(14)
        header = QHBoxLayout()
        heading = QLabel(tr("guest_directory"))
        heading.setObjectName("workspaceHeading")
        header.addWidget(heading, 1)
        if self._allow_registration:
            register = QPushButton(tr("guest_register"))
            register.setObjectName("workspacePrimary")
            register.clicked.connect(self.open_registration)
            header.addWidget(register)
        layout.addLayout(header)
        subtitle = QLabel(tr("guest_directory_hint"))
        subtitle.setObjectName("workspaceMuted")
        layout.addWidget(subtitle)

        controls = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setObjectName("guestSearch")
        self.search.setPlaceholderText(tr("guest_search_placeholder"))
        self.search.setAccessibleName(tr("guest_search_placeholder"))
        self.search.setClearButtonEnabled(True)
        self.search.setMaxLength(120)
        self.search.setMinimumHeight(36)
        self.search.returnPressed.connect(self.search_directory)
        controls.addWidget(self.search, 1)
        search_button = QPushButton(tr("search"))
        search_button.clicked.connect(self.search_directory)
        controls.addWidget(search_button)
        refresh = QPushButton(tr("refresh"))
        refresh.clicked.connect(self.reload)
        controls.addWidget(refresh)
        self.details_button = QPushButton(tr("guest_open_details"))
        self.details_button.setEnabled(False)
        self.details_button.clicked.connect(self.open_details)
        controls.addWidget(self.details_button)
        layout.addLayout(controls)

        self.table = _table(("guest_id", "guest_name", "guest_phone", "guest_email", "guest_registered"))
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(
            lambda: self.details_button.setEnabled(self.table.currentRow() >= 0
                                                   and bool(self.table.selectedItems()))
        )
        self.table.cellDoubleClicked.connect(lambda *_: self.open_details())
        layout.addWidget(self.table, 1)

        footer = QHBoxLayout()
        self.message = QLabel()
        self.message.setObjectName("workspaceMuted")
        self.message.setWordWrap(True)
        footer.addWidget(self.message, 1)
        self.page_label = QLabel()
        footer.addWidget(self.page_label)
        self.previous_button = QPushButton(tr("guest_previous"))
        self.previous_button.setEnabled(False)
        self.previous_button.clicked.connect(self.previous_page)
        footer.addWidget(self.previous_button)
        self.next_button = QPushButton(tr("guest_next"))
        self.next_button.setEnabled(False)
        self.next_button.clicked.connect(self.next_page)
        footer.addWidget(self.next_button)
        layout.addLayout(footer)

    def reload(self):
        self._load(self._search, self._cursors)

    def search_directory(self):
        self._load(self.search.text(), [None])

    def previous_page(self):
        if len(self._cursors) > 1:
            self._load(self._search, self._cursors[:-1])

    def next_page(self):
        if self._has_next and self._guests:
            self._load(self._search, [*self._cursors, self._guests[-1].guest_id])

    def _load(self, search, cursors):
        try:
            guests, has_next = self.service.list_guests(
                actor=self.actor, search=search, after_id=cursors[-1]
            )
        except AuthorizationError:
            self.access_revoked.emit()
            return False
        except GuestError as error:
            self.message.setText(tr(str(error)))
            return False
        self._search, self._cursors = search, cursors
        self._guests, self._has_next = guests, has_next
        self.table.clearSelection()
        self.table.setRowCount(len(guests))
        for row, guest in enumerate(guests):
            _set_row(self.table, row, (guest.guest_id, guest.full_name, guest.phone,
                                       guest.email, guest.registered_on.strftime("%d.%m.%Y")))
        self.message.setText("" if guests else tr("guest_empty"))
        self.page_label.setText(tr("guest_page", number=len(cursors)))
        self.previous_button.setEnabled(len(cursors) > 1)
        self.next_button.setEnabled(has_next)
        return True

    def open_registration(self):
        if not self._allow_registration:
            raise AuthorizationError("Guest registration is unavailable in this read-only directory")
        dialog = GuestRegistrationDialog(self.actor, self.service, self)
        dialog.access_revoked.connect(self.access_revoked.emit)
        result = dialog.exec()
        guest_id = dialog.guest_id
        dialog.deleteLater()
        if result == QDialog.DialogCode.Accepted:
            self.search.clear()
            if self._load("", [None]):
                self.message.setText(tr("guest_registered_success", guest_id=guest_id))
            else:
                self.message.setText(tr("guest_registered_refresh_failed", guest_id=guest_id))

    def open_details(self):
        row = self.table.currentRow()
        if not self.table.selectedItems() or not 0 <= row < len(self._guests):
            return
        try:
            details = self.service.get_details(actor=self.actor, guest_id=self._guests[row].guest_id)
        except AuthorizationError:
            self.access_revoked.emit()
            return
        except GuestError as error:
            self.message.setText(tr(str(error)))
            return
        if details is None:
            self.message.setText(tr("guest_not_found"))
            return
        dialog = GuestDetailsDialog(details, self)
        dialog.exec()
        dialog.deleteLater()


class GuestDetailsDialog(QDialog):
    def __init__(self, details, parent=None):
        super().__init__(parent)
        summary = details.summary
        self.setWindowTitle(tr("guest_details_title", guest_id=summary.guest_id))
        self.resize(780, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(16)
        heading = QLabel()
        heading.setTextFormat(Qt.TextFormat.PlainText)
        heading.setText(summary.full_name)
        heading.setObjectName("workspaceHeading")
        layout.addWidget(heading)
        form = QFormLayout()
        form.setVerticalSpacing(6)
        for key, value in (
            ("guest_phone", summary.phone), ("guest_email", summary.email),
            ("guest_birth_date", details.birth_date.strftime("%d.%m.%Y")),
            ("guest_citizenship", details.citizenship), ("guest_city", details.city),
            ("guest_registered", summary.registered_on.strftime("%d.%m.%Y")),
        ):
            label = QLabel()
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setText(value)
            label.setWordWrap(True)
            form.addRow(tr(key), label)
        layout.addLayout(form)
        title = QLabel(tr("guest_related_bookings", count=BOOKING_HISTORY_LIMIT))
        title.setObjectName("shellSection")
        layout.addWidget(title)
        if details.bookings:
            table = _table(("booking_id", "booking_room", "booking_check_in",
                            "booking_check_out", "booking_status"))
            # Keep four full rows visible, including when a horizontal scrollbar is needed.
            table.setMinimumHeight(
                table.horizontalHeader().sizeHint().height()
                + 4 * table.verticalHeader().defaultSectionSize()
                + table.horizontalScrollBar().sizeHint().height()
                + 2 * table.frameWidth()
            )
            table.horizontalHeader().setStretchLastSection(True)
            table.setRowCount(len(details.bookings))
            for row, booking in enumerate(details.bookings):
                status_key = {
                    "reserved": "status_reserved", "checked_in": "status_checked_in",
                    "checked_out": "status_checked_out", "cancelled": "status_cancelled",
                }.get(booking.status)
                _set_row(table, row, (booking.booking_id, booking.room_number,
                                     booking.arrival.strftime("%d.%m.%Y"),
                                     booking.departure.strftime("%d.%m.%Y"),
                                     tr(status_key) if status_key else booking.status))
            layout.addWidget(table, 1)
        else:
            layout.addWidget(QLabel(tr("guest_no_bookings")))
            layout.addStretch()
        close = QPushButton(tr("close"))
        close.clicked.connect(self.accept)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
