"""Reception overview with current hotel metrics and the next arrivals."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout
from localization.widgets import QLabel, QPushButton, QWidget

from localization import tr
from services.permissions import AuthorizationError
from services.reception_dashboard_service import ReceptionDashboardError, ReceptionDashboardService
from ui.employee.rooms_page import _fill_row, _table


class ReceptionDashboardPage(QWidget):
    access_revoked = Signal()
    open_bookings_requested = Signal()

    def __init__(self, actor, service=None):
        super().__init__()
        self.actor = actor
        self.service = service if service is not None else ReceptionDashboardService()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(38, 30, 38, 30)
        layout.setSpacing(18)
        header = QHBoxLayout()
        heading = QLabel(tr("reception_heading"))
        heading.setObjectName("workspaceHeading")
        header.addWidget(heading, 1)
        refresh = QPushButton(tr("refresh"))
        refresh.clicked.connect(self.reload)
        header.addWidget(refresh)
        layout.addLayout(header)
        self.date_label = QLabel()
        self.date_label.setObjectName("workspaceMuted")
        layout.addWidget(self.date_label)
        grid = QGridLayout()
        grid.setSpacing(24)
        self.metrics = {}
        for index, (name, key) in enumerate((
            ("arrivals", "reception_arrivals"), ("departures", "reception_departures"),
            ("occupied", "metric_occupied_rooms"), ("available", "metric_available_rooms"),
            ("upcoming", "reception_upcoming"),
        )):
            column = QVBoxLayout()
            label = QLabel(tr(key))
            label.setWordWrap(True)
            column.addWidget(label)
            value = QLabel("—")
            value.setObjectName("workspaceHeading")
            self.metrics[name] = value
            column.addWidget(value)
            grid.addLayout(column, index // 3, index % 3)
        layout.addLayout(grid)
        upcoming = QHBoxLayout()
        upcoming.addWidget(QLabel(tr("reception_next_bookings")), 1)
        bookings = QPushButton(tr("reception_open_bookings"))
        bookings.clicked.connect(self.open_bookings_requested.emit)
        upcoming.addWidget(bookings)
        layout.addLayout(upcoming)
        self.table = _table(("booking_id", "booking_guest", "booking_room", "booking_check_in", "booking_check_out"))
        layout.addWidget(self.table, 1)
        self.message = QLabel()
        self.message.setObjectName("workspaceMuted")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

    def reload(self):
        try:
            data = self.service.load(actor=self.actor)
        except AuthorizationError:
            self.access_revoked.emit()
            return
        except ReceptionDashboardError as error:
            for value in self.metrics.values():
                value.setText("—")
            self.table.setRowCount(0)
            self.date_label.clear()
            self.message.setText(tr(str(error)))
            return
        self.date_label.setText(tr("reception_hotel_date", date=data.hotel_date.strftime("%d.%m.%Y")))
        for name, label in self.metrics.items():
            label.setText(str(getattr(data, name)))
        self.table.setRowCount(len(data.reservations))
        for row, booking in enumerate(data.reservations):
            _fill_row(self.table, row, (booking.booking_id, f"{booking.last_name} {booking.first_name}",
                booking.room_number, booking.arrival.strftime("%d.%m.%Y"), booking.departure.strftime("%d.%m.%Y")))
        self.message.setText("" if data.reservations else tr("reception_no_upcoming"))
