"""Reception payment directory. Registration remains in booking details."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QVBoxLayout
from localization.widgets import QComboBox, QLabel, QPushButton, QWidget

from localization import tr
from services.booking_service import BookingDataError, BookingService
from services.payment_service import PAYMENT_STATUSES, PaymentError, PaymentService
from services.permissions import AuthorizationError
from ui.employee.rooms_page import _fill_row, _table
from ui.owner.bookings_page import BookingDetailsDialog, BookingsPage


class PaymentsPage(QWidget):
    access_revoked = Signal()

    def __init__(self, actor, service=None, booking_service=None):
        super().__init__()
        self.actor = actor
        self.service = service if service is not None else PaymentService()
        self.bookings = booking_service if booking_service is not None else BookingService()
        self._payments = ()
        self._page = 0
        self._more = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(38, 30, 38, 24)
        layout.setSpacing(14)
        heading = QLabel(tr("nav_payments"))
        heading.setObjectName("workspaceHeading")
        layout.addWidget(heading)
        controls = QHBoxLayout()
        controls.addWidget(QLabel(tr("payment_status")))
        self.status = QComboBox()
        self.status.setMinimumHeight(34)
        self.status.addItem(tr("booking_status_all"), None)
        for status in PAYMENT_STATUSES:
            self.status.addItem(BookingDetailsDialog._payment_status(status), status)
        self.status.currentIndexChanged.connect(self.apply_filter)
        controls.addWidget(self.status)
        controls.addStretch()
        refresh = QPushButton(tr("refresh"))
        refresh.clicked.connect(self.reload)
        controls.addWidget(refresh)
        self.open_button = QPushButton(tr("booking_open_details"))
        self.open_button.setEnabled(False)
        self.open_button.clicked.connect(self.open_booking)
        controls.addWidget(self.open_button)
        layout.addLayout(controls)
        self.table = _table(("payment_id", "booking_id", "booking_guest", "payment_amount",
                             "payment_method", "payment_status", "payment_date"))
        header = self.table.horizontalHeader()
        for column in (0, 1, 3, 4, 5, 6):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(
            lambda: self.open_button.setEnabled(bool(self.table.selectedItems()))
        )
        self.table.cellDoubleClicked.connect(lambda *_: self.open_booking())
        layout.addWidget(self.table, 1)
        footer = QHBoxLayout()
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setObjectName("workspaceMuted")
        footer.addWidget(self.message, 1)
        self.page_label = QLabel()
        footer.addWidget(self.page_label)
        self.previous = QPushButton(tr("guest_previous"))
        self.next = QPushButton(tr("guest_next"))
        self.previous.clicked.connect(lambda: self._load(max(0, self._page - 1)))
        self.next.clicked.connect(lambda: self._load(self._page + 1) if self._more else None)
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        footer.addWidget(self.previous)
        footer.addWidget(self.next)
        layout.addLayout(footer)

    def apply_filter(self, *_):
        self._load(0)

    def reload(self):
        self._load(self._page)

    def _load(self, page):
        self._payments = ()
        self._more = False
        self._page = page
        self.table.setRowCount(0)
        self.open_button.setEnabled(False)
        self.next.setEnabled(False)
        self.previous.setEnabled(page > 0)
        self.page_label.setText(tr("guest_page", number=page + 1))
        try:
            self._payments, self._more = self.service.list_payments(
                actor=self.actor, status=self.status.currentData(), page=page,
            )
        except AuthorizationError:
            self.access_revoked.emit()
            return
        except PaymentError as error:
            self.message.setText(tr(error.code))
            return
        self.next.setEnabled(self._more)
        self.table.setRowCount(len(self._payments))
        for row, payment in enumerate(self._payments):
            _fill_row(self.table, row, (
                payment.payment_id, payment.booking_id, f"{payment.last_name} {payment.first_name}",
                BookingsPage._format_amount(payment.amount), BookingDetailsDialog._payment_method(payment.method),
                BookingDetailsDialog._payment_status(payment.status), BookingDetailsDialog._format_datetime(payment.payment_date),
            ))
        self.message.setText("" if self._payments else tr("payments_empty"))

    def open_booking(self):
        row = self.table.currentRow()
        if not self.table.selectedItems() or not 0 <= row < len(self._payments):
            return
        try:
            details = self.bookings.get_booking_details(actor=self.actor, booking_id=self._payments[row].booking_id)
        except AuthorizationError:
            self.access_revoked.emit()
            return
        except BookingDataError:
            self.message.setText(tr("booking_details_error"))
            return
        if details is None:
            self.message.setText(tr("booking_not_found"))
            return
        dialog = BookingDetailsDialog(
            details, self, actor=self.actor, booking_service=self.bookings, payment_service=self.service,
        )
        dialog.access_revoked.connect(self.access_revoked.emit)
        dialog.exec()
        dialog.deleteLater()
        self.reload()
