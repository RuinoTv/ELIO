"""Room directory and read-only room details for the front desk."""

from PySide6.QtCore import QLocale, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QMessageBox, QVBoxLayout
from localization.widgets import QComboBox, QDialog, QFormLayout, QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QTextBrowser, QWidget

from localization import tr
from services.permissions import AuthorizationError, Permission, has_permission
from services.room_service import BOOKING_LIMIT, ROOM_STATUSES, CleaningError, RoomDataError, RoomDetails, RoomService
from services.sessions import AuthenticatedUser
from ui.theme import themed


_CATEGORY_LABELS = {
    "Economy": "room_category_economy",
    "Business": "room_category_business",
    "Luxury": "room_category_luxury",
}
_BOOKING_LABELS = {
    "reserved": "status_reserved",
    "checked_in": "status_checked_in",
    "checked_out": "status_checked_out",
    "cancelled": "status_cancelled",
}


def _category(value: str) -> str:
    key = _CATEGORY_LABELS.get(value)
    return tr(key) if key else value


def _rate(value) -> str:
    return QLocale("ru").toString(float(value), "f", 2)


def _table(headers: tuple[str, ...]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels([tr(key) for key in headers])
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(39)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.setShowGrid(False)
    table.setMouseTracking(True)
    table.setAlternatingRowColors(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    table.setStyleSheet(themed("""
        QTableWidget { selection-background-color: @SELECTED@; }
        QTableWidget::item { border-bottom: 1px solid @BORDER@; padding: 6px; }
        QTableWidget::item:hover:!selected { background: @HOVER@; }
    """))
    return table


def _fill_row(table, row, values):
    for column, value in enumerate(values):
        item = QTableWidgetItem(str(value))
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        table.setItem(row, column, item)


def _status_badge(status: str) -> QLabel:
    label = QLabel(tr(f"room_status_{status}"))
    label.setStyleSheet(themed("""
        QLabel { background: @SELECTED@; color: @TEXT@; border-radius: 9px; padding: 3px 9px; }
    """))
    return label


class RoomsPage(QWidget):
    access_revoked = Signal()
    _SORT_COLUMNS = {0: "number", 1: "category", 4: "price", 5: "status"}

    def __init__(self, actor: AuthenticatedUser, service: RoomService | None = None) -> None:
        super().__init__()
        self.actor = actor
        self.service = service if service is not None else RoomService()
        self._page = 0
        self._search = ""
        self._sort = "number"
        self._descending = False
        self._rooms = ()
        self._has_next = False
        self._cleaning_running = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(38, 30, 38, 24)
        layout.setSpacing(14)
        title = QLabel(tr("room_directory"))
        title.setObjectName("workspaceHeading")
        layout.addWidget(title)
        subtitle = QLabel(tr("room_directory_hint"))
        subtitle.setObjectName("workspaceMuted")
        layout.addWidget(subtitle)

        controls = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("room_search_placeholder"))
        self.search.setAccessibleName(tr("room_search_placeholder"))
        self.search.setMaxLength(80)
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumHeight(36)
        self.search.returnPressed.connect(self.apply_filters)
        controls.addWidget(self.search, 1)
        find = QPushButton(tr("search"))
        find.clicked.connect(self.apply_filters)
        controls.addWidget(find)
        self.status_filter = QComboBox()
        self.status_filter.setMinimumHeight(36)
        self.status_filter.setAccessibleName(tr("room_status"))
        self.status_filter.addItem(tr("booking_status_all"), None)
        for status in ROOM_STATUSES:
            self.status_filter.addItem(tr(f"room_status_{status}"), status)
        self.status_filter.currentIndexChanged.connect(self.apply_filters)
        controls.addWidget(self.status_filter)
        refresh = QPushButton(tr("refresh"))
        refresh.clicked.connect(self.reload)
        controls.addWidget(refresh)
        self.details_button = QPushButton(tr("room_open_details"))
        self.details_button.setEnabled(False)
        self.details_button.clicked.connect(self.open_details)
        controls.addWidget(self.details_button)
        self.cleaning_button = None
        if actor.user_role == "employee" and has_permission(actor, Permission.COMPLETE_CLEANING):
            self.cleaning_button = QPushButton(tr("cleaning_complete"))
            self.cleaning_button.setEnabled(False)
            self.cleaning_button.clicked.connect(self.complete_cleaning)
            controls.addWidget(self.cleaning_button)
        layout.addLayout(controls)

        self.table = _table(("room_number", "room_category", "room_floor", "room_capacity",
                             "room_nightly_rate", "room_status"))
        header = self.table.horizontalHeader()
        header.setSectionsClickable(True)
        header.setSortIndicator(0, Qt.SortOrder.AscendingOrder)
        header.setSortIndicatorShown(True)
        header.sectionClicked.connect(self._sort_from_header)
        self.table.itemSelectionChanged.connect(
            lambda: self.details_button.setEnabled(bool(self.table.selectedItems()))
        )
        self.table.cellDoubleClicked.connect(lambda *_: self.open_details())
        self.table.itemSelectionChanged.connect(self._update_cleaning_action)
        layout.addWidget(self.table, 1)

        footer = QHBoxLayout()
        self.message = QLabel()
        self.message.setObjectName("workspaceMuted")
        self.message.setWordWrap(True)
        footer.addWidget(self.message, 1)
        self.page_label = QLabel()
        footer.addWidget(self.page_label)
        self.previous = QPushButton(tr("guest_previous"))
        self.next = QPushButton(tr("guest_next"))
        self.previous.clicked.connect(lambda: self._load(max(0, self._page - 1)))
        self.next.clicked.connect(lambda: self._load(self._page + 1) if self._has_next else None)
        for button in (self.previous, self.next):
            button.setEnabled(False)
            footer.addWidget(button)
        layout.addLayout(footer)

    def reload(self) -> None:
        self._load(self._page)

    def _update_cleaning_action(self):
        if self.cleaning_button is None:
            return
        row = self.table.currentRow()
        self.cleaning_button.setEnabled(
            not self._cleaning_running and has_permission(self.actor, Permission.COMPLETE_CLEANING)
            and bool(self.table.selectedItems()) and 0 <= row < len(self._rooms)
            and self._rooms[row].status == "cleaning"
        )

    def complete_cleaning(self):
        row = self.table.currentRow()
        if (self._cleaning_running or not self.table.selectedItems() or not 0 <= row < len(self._rooms)
                or not has_permission(self.actor, Permission.COMPLETE_CLEANING)):
            return
        room = self._rooms[row]
        if room.status != "cleaning":
            return
        self._cleaning_running = True
        self._update_cleaning_action()
        try:
            if QMessageBox.question(
                self, tr("cleaning_complete"), tr("cleaning_confirm", room=room.number),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                return
            self.service.complete_cleaning(actor=self.actor, room_id=room.room_id)
            self.reload()
            self.message.setText(tr("cleaning_success", room=room.number))
        except AuthorizationError:
            self.access_revoked.emit()
        except CleaningError as error:
            self.message.setText(tr(str(error)))
        finally:
            self._cleaning_running = False
            self._update_cleaning_action()

    def apply_filters(self, *_args) -> None:
        self._search = self.search.text().strip()
        self._load(0)

    def _sort_from_header(self, column: int) -> None:
        sort = self._SORT_COLUMNS.get(column)
        if sort is not None:
            self._descending = sort == self._sort and not self._descending
            self._sort = sort
            self._load(0)
        active = next(key for key, value in self._SORT_COLUMNS.items() if value == self._sort)
        self.table.horizontalHeader().setSortIndicator(
            active, Qt.SortOrder.DescendingOrder if self._descending else Qt.SortOrder.AscendingOrder
        )

    def _load(self, page: int) -> None:
        self._page = page
        self._rooms = ()
        self._has_next = False
        self.table.setRowCount(0)
        self.details_button.setEnabled(False)
        self.next.setEnabled(False)
        self.previous.setEnabled(page > 0)
        self.page_label.setText(tr("guest_page", number=page + 1))
        try:
            self._rooms, self._has_next = self.service.list_rooms(
                actor=self.actor, search=self._search, status=self.status_filter.currentData(),
                sort_by=self._sort, descending=self._descending, page=page,
                category_matches=tuple(category for category in _CATEGORY_LABELS
                                       if self._search and self._search.casefold() in _category(category).casefold()),
            )
        except AuthorizationError:
            self.access_revoked.emit()
            return
        except RoomDataError:
            self.message.setText(tr("room_load_error"))
            return
        self.message.setText("" if self._rooms else tr("room_empty"))
        self.next.setEnabled(self._has_next)
        self.table.setRowCount(len(self._rooms))
        for row, room in enumerate(self._rooms):
            _fill_row(self.table, row, (room.number, _category(room.category), room.floor,
                                       room.capacity, _rate(room.nightly_rate), tr(f"room_status_{room.status}")))
            # The item keeps the status available to keyboard and accessibility tools.
            self.table.item(row, 5).setForeground(Qt.GlobalColor.transparent)
            cell = QWidget()
            cell.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            wrapper = QHBoxLayout(cell)
            wrapper.setContentsMargins(0, 0, 0, 0)
            wrapper.addWidget(_status_badge(room.status), alignment=Qt.AlignmentFlag.AlignCenter)
            self.table.setCellWidget(row, 5, cell)

    def open_details(self) -> None:
        row = self.table.currentRow()
        if not self.table.selectedItems() or not 0 <= row < len(self._rooms):
            return
        try:
            details = self.service.get_details(actor=self.actor, room_id=self._rooms[row].room_id)
        except AuthorizationError:
            self._rooms = ()
            self.table.setRowCount(0)
            self.access_revoked.emit()
            return
        except RoomDataError:
            self.message.setText(tr("room_load_error"))
            return
        if details is None:
            self.message.setText(tr("room_not_found"))
            return
        dialog = RoomDetailsDialog(details, self)
        dialog.exec()
        dialog.deleteLater()


class RoomDetailsDialog(QDialog):
    def __init__(self, details: RoomDetails, parent=None) -> None:
        super().__init__(parent)
        room = details.room
        self.setWindowTitle(tr("room_details_title", number=room.number))
        self.resize(780, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 16, 26, 16)
        layout.setSpacing(8)
        heading = QLabel(tr("room_details_title", number=room.number))
        heading.setTextFormat(Qt.TextFormat.PlainText)
        heading.setObjectName("workspaceHeading")
        layout.addWidget(heading)
        form = QFormLayout()
        form.setVerticalSpacing(4)
        for key, value in (
            ("room_category", _category(room.category)), ("room_floor", str(room.floor)),
            ("room_capacity", str(room.capacity)), ("room_nightly_rate", _rate(room.nightly_rate)),
            ("room_last_cleaned", details.last_cleaned.strftime("%d.%m.%Y")
             if details.last_cleaned else tr("room_not_recorded")),
        ):
            label = QLabel(value)
            label.setTextFormat(Qt.TextFormat.PlainText)
            form.addRow(tr(key), label)
        form.addRow(tr("room_status"), _status_badge(room.status))
        layout.addLayout(form)
        if details.description:
            layout.addWidget(QLabel(tr("room_description")))
            description = QTextBrowser()
            description.setPlainText(details.description)
            # Keep two lines available without letting the description crowd out history.
            description.setMaximumHeight(
                2 * description.fontMetrics().lineSpacing()
                + int(2 * description.document().documentMargin())
                + 12  # Match the existing 6 px text padding above and below.
                + 2 * description.frameWidth()
            )
            description.setStyleSheet(themed("QTextBrowser { background: @SURFACE_2@; border: 0; padding: 6px; }"))
            layout.addWidget(description)
        title = QLabel(tr("room_related_bookings", count=BOOKING_LIMIT))
        title.setObjectName("shellSection")
        layout.addWidget(title)
        if details.bookings:
            table = _table(("booking_id", "booking_check_in", "booking_check_out", "booking_status"))
            table.setMinimumHeight(
                table.horizontalHeader().sizeHint().height()
                + 4 * table.verticalHeader().defaultSectionSize()
                + 2 * table.frameWidth()
            )
            table.setRowCount(len(details.bookings))
            for row, booking in enumerate(details.bookings):
                key = _BOOKING_LABELS.get(booking.status)
                _fill_row(table, row, (booking.booking_id, booking.arrival.strftime("%d.%m.%Y"),
                                       booking.departure.strftime("%d.%m.%Y"), tr(key) if key else booking.status))
            layout.addWidget(table, 1)
        else:
            layout.addWidget(QLabel(tr("room_no_bookings")))
            layout.addStretch()
        close = QPushButton(tr("close"))
        close.clicked.connect(self.accept)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
