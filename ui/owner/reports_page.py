"""Owner period reports in the shared Emerald workspace."""

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QScrollArea, QVBoxLayout, QHeaderView
from localization.widgets import QDateEdit, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QWidget

from localization import tr
from services.owner_reports_service import OwnerReportsService, ReportError
from services.permissions import AuthorizationError
from ui.owner.bookings_page import BookingDetailsDialog, BookingsPage
from ui.theme import themed


def _label(text, name=""):
    widget = QLabel(text)
    widget.setObjectName(name)
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def _table(keys):
    widget = QTableWidget(0, len(keys))
    widget.setHorizontalHeaderLabels([tr(key) for key in keys])
    widget.verticalHeader().hide()
    widget.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    widget.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
    widget.setShowGrid(False)
    widget.setAlternatingRowColors(True)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    widget.setMinimumHeight(145)
    return widget


class OwnerReportsPage(QWidget):
    access_revoked = Signal()

    def __init__(self, actor, service=None):
        super().__init__()
        self.actor = actor
        self.service = service if service is not None else OwnerReportsService()
        self._loading = False
        root = QVBoxLayout(self)
        root.setContentsMargins(38, 30, 38, 24)
        root.setSpacing(14)
        root.addWidget(_label(tr("nav_reports"), "workspaceHeading"))
        controls = QHBoxLayout()
        today = QDate.currentDate()
        self.start = QDateEdit(QDate(today.year(), today.month(), 1))
        self.end = QDateEdit(today)
        for key, field in (("reports_start", self.start), ("reports_end", self.end)):
            controls.addWidget(QLabel(tr(key)))
            field.setCalendarPopup(True)
            field.setDisplayFormat("dd.MM.yyyy")
            field.setMinimumHeight(34)
            field.setAccessibleName(tr(key))
            controls.addWidget(field)
            field.dateChanged.connect(self._period_changed)
        controls.addStretch()
        self.generate = QPushButton(tr("reports_generate"))
        self.generate.setObjectName("workspacePrimary")
        self.generate.clicked.connect(self.reload)
        controls.addWidget(self.generate)
        root.addLayout(controls)
        self.message = _label("", "workspaceMuted")
        root.addWidget(self.message)
        scroll = QScrollArea()
        scroll.setObjectName("reportsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        content.setObjectName("reportsContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 12, 0)
        layout.setSpacing(16)
        self.values = {}
        grid = QGridLayout()
        grid.setSpacing(18)
        keys = (
            "reports_gross", "reports_payment_count", "reports_created",
            "reports_arrivals", "reports_departures", "reports_booked_nights",
            "reports_capacity_nights", "reports_utilization",
        )
        for index, key in enumerate(keys):
            column = QVBoxLayout()
            column.addWidget(_label(tr(key), "workspaceMuted"))
            value = _label("—", "workspaceHeading")
            self.values[key] = value
            column.addWidget(value)
            grid.addLayout(column, index // 3, index % 3)
        layout.addLayout(grid)
        layout.addWidget(_label(tr("reports_refund_note"), "workspaceMuted"))
        layout.addWidget(_label(tr("reports_booking_note"), "workspaceMuted"))
        layout.addWidget(_label(tr("reports_occupancy_note"), "workspaceMuted"))
        layout.addWidget(_label(tr("reports_methods")))
        self.methods = _table(("payment_method", "reports_payment_count", "reports_gross"))
        layout.addWidget(self.methods)
        layout.addWidget(_label(tr("reports_status_heading")))
        self.statuses = _table(("booking_status", "reports_booking_count"))
        layout.addWidget(self.statuses)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)
        self.setStyleSheet(themed("""
            QScrollArea#reportsScroll, QScrollArea#reportsScroll > QWidget,
            QWidget#reportsContent { background: @SURFACE@; border: 0; }
        """))

    def _clear(self):
        for label in self.values.values():
            label.setText("—")
        self.methods.setRowCount(0)
        self.statuses.setRowCount(0)

    def _period_changed(self, *_):
        self._clear()
        self.message.setText(tr("reports_period_changed"))

    def reload(self):
        if self._loading:
            return
        self._loading = True
        self.generate.setEnabled(False)
        self._clear()
        self.message.setText(tr("owner_section_loading"))
        self.message.repaint()
        self.setCursor(Qt.CursorShape.WaitCursor)
        try:
            if not all(field.date().isValid() and field.hasAcceptableInput() for field in (self.start, self.end)):
                raise ReportError("reports_invalid_dates")
            data = self.service.load(
                actor=self.actor, start=self.start.date().toPython(), end=self.end.date().toPython(),
            )
            numbers = {
                "reports_gross": BookingsPage._format_amount(data.gross_receipts) + " ₸",
                "reports_payment_count": str(data.payment_count), "reports_created": str(data.bookings_created),
                "reports_arrivals": str(data.scheduled_arrivals), "reports_departures": str(data.scheduled_departures),
                "reports_booked_nights": str(data.booked_room_nights),
                "reports_capacity_nights": str(data.inventory_room_nights),
                "reports_utilization": "—" if data.booking_utilization is None else (
                    BookingsPage._format_amount(data.booking_utilization) + " %"
                ),
            }
            for key, value in numbers.items():
                self.values[key].setText(value)
            self.methods.setRowCount(len(data.methods))
            for row, method in enumerate(data.methods):
                for column, value in enumerate((
                    BookingDetailsDialog._payment_method(method.method), str(method.count),
                    BookingsPage._format_amount(method.amount) + " ₸",
                )):
                    self.methods.setItem(row, column, QTableWidgetItem(value))
            self.statuses.setRowCount(len(data.current_statuses))
            for row, (status, count) in enumerate(data.current_statuses):
                self.statuses.setItem(row, 0, QTableWidgetItem(BookingsPage._status_label(status)))
                self.statuses.setItem(row, 1, QTableWidgetItem(str(count)))
            self.message.setText(tr("reports_empty") if data.empty else tr(
                "reports_period", start=data.start.strftime("%d.%m.%Y"), end=data.end.strftime("%d.%m.%Y"),
            ))
        except AuthorizationError:
            self.access_revoked.emit()
        except ReportError as error:
            self.message.setText(tr(str(error)))
        finally:
            self._loading = False
            self.generate.setEnabled(True)
            self.unsetCursor()
