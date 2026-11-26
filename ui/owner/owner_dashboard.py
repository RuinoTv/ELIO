"""Owner dashboard and navigation for the ELIO desktop application."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHeaderView, QHBoxLayout, QVBoxLayout
from localization.widgets import QLabel, QPushButton, QTableWidget, QTableWidgetItem, QWidget

from localization import tr
from services.auth_service import AuthenticatedUser
from services.dashboard_service import (
    DashboardDataError,
    OwnerDashboardData,
    OwnerDashboardService,
)
from ui.components.workspace_shell import WorkspaceShell
from ui.owner.bookings_page import BookingsPage
from ui.owner.employee_accounts_page import EmployeeAccountsPage
from services.owner_workspace_service import OwnerWorkspaceService
from ui.owner.workspace_pages import OwnerPaymentsPage, OwnerRoomsPage
from ui.owner.reports_page import OwnerReportsPage
from ui.owner.guests_page import OwnerGuestsPage
from ui.owner.cleaning_page import OwnerCleaningPage
from ui.owner.shifts_page import OwnerShiftsPage
from ui.owner.settings_page import OwnerSettingsPage
from ui.theme import themed
from services.permissions import AuthorizationError, Permission


class OwnerDashboardWidget(WorkspaceShell):
    """Owner dashboard with a persistent sidebar and read-only hotel metrics."""


    _SECTIONS = (
        ("dashboard", "nav_dashboard"),
        ("bookings", "nav_bookings"),
        ("rooms", "nav_rooms"),
        ("guests", "nav_guests"),
        ("payments", "nav_payments"),
        ("employees", "nav_employees"),
        ("reports", "nav_reports"),
        ("cleaning", "nav_cleaning"),
        ("shifts", "nav_shifts"),
        ("settings", "nav_settings"),
    )

    _METRICS = (
        ("total_rooms", "metric_total_rooms"),
        ("available_rooms", "metric_available_rooms"),
        ("occupied_rooms", "metric_occupied_rooms"),
        ("reserved_rooms", "metric_reserved_rooms"),
        ("active_bookings", "metric_active_bookings"),
        ("total_guests", "metric_total_guests"),
        ("total_payments", "metric_total_payments"),
        ("revenue_this_month", "metric_month_revenue"),
    )

    def __init__(
        self,
        user: AuthenticatedUser,
        dashboard_service: OwnerDashboardService | None = None,
    ) -> None:
        super().__init__(user, self._SECTIONS, role="owner", entry_permission=Permission.VIEW_OWNER_DASHBOARD)
        self._dashboard_service = dashboard_service or OwnerDashboardService()
        self._metric_values: dict[str, QLabel] = {}
        self.add_page("dashboard", self._build_dashboard_page())
        bookings = BookingsPage(user)
        bookings.access_revoked.connect(self.access_revoked.emit)
        self.add_page("bookings", bookings)
        employees = EmployeeAccountsPage(user)
        employees.access_revoked.connect(self.access_revoked.emit)
        self.add_page("employees", employees)
        owner_reads = OwnerWorkspaceService()
        rooms = OwnerRoomsPage(user, service=owner_reads)
        rooms.access_revoked.connect(self.access_revoked.emit)
        self.add_page("rooms", rooms)
        payments = OwnerPaymentsPage(user, service=owner_reads)
        payments.access_revoked.connect(self.access_revoked.emit)
        self.add_page("payments", payments)
        guests = OwnerGuestsPage(user)
        guests.access_revoked.connect(self.access_revoked.emit)
        self.add_page("guests", guests)
        reports = OwnerReportsPage(user)
        reports.access_revoked.connect(self.access_revoked.emit)
        self.add_page("reports", reports)
        cleaning = OwnerCleaningPage(user)
        cleaning.access_revoked.connect(self.access_revoked.emit)
        self.add_page("cleaning", cleaning)
        shifts = OwnerShiftsPage(user)
        shifts.access_revoked.connect(self.access_revoked.emit)
        self.add_page("shifts", shifts)
        settings = OwnerSettingsPage(user)
        settings.access_revoked.connect(self.access_revoked.emit)
        self.add_page("settings", settings)
        for section, title_key in self._SECTIONS[2:]:
            if section not in ("employees", "rooms", "payments", "reports", "guests", "cleaning", "shifts", "settings"):
                self.add_page(section, self.placeholder_page(title_key))

        self.setStyleSheet(
            themed("""
            QLabel#pageTitle { color: @TEXT@; font-size: 27px; font-weight: 500; }
            QLabel#pageWelcome { color: @SECONDARY_TEXT@; font-size: 13px; }
            QPushButton#refreshButton {
                min-height: 36px; padding: 0 13px; color: @TEXT@;
                background: @SURFACE_2@; border: 1px solid @BORDER@; border-radius: 4px;
            }
            QPushButton#refreshButton:hover { background: @HOVER@; border-color: @GOLD@; }
            QPushButton#refreshButton:pressed { background: @ACCENT@; }
            QPushButton#refreshButton:disabled {
                color: @DISABLED_TEXT@; background: @DISABLED_BG@; border-color: @BORDER@;
            }
            QWidget#metricCell { background: transparent; }
            QLabel#metricLabel { color: @SECONDARY_TEXT@; font-size: 12px; }
            QLabel#metricValue { color: @TEXT@; font-size: 27px; font-weight: 500; }
            QLabel#metricNote { color: @GOLD@; font-size: 10px; }
            QLabel#subsectionTitle { color: @TEXT@; font-size: 18px; font-weight: 500; }
            QTableWidget#recentBookings {
                background: @SURFACE_2@; alternate-background-color: @SURFACE@;
                border: 0; gridline-color: @BORDER@; color: @TEXT@;
                selection-background-color: @ACCENT@; selection-color: @WHITE@;
            }
            QHeaderView::section {
                background: @SURFACE@; color: @GOLD@; border: 0;
                border-bottom: 1px solid @ACCENT@; padding: 9px 8px; font-size: 11px;
            }
            QTableWidget::item { border-bottom: 1px solid @BORDER@; padding: 5px; }
            QLabel#emptyState, QLabel#placeholderText { color: @SECONDARY_TEXT@; font-size: 14px; }
            QLabel#dashboardError { color: @ERROR@; font-size: 12px; }
            """)
        )
    def _build_dashboard_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("dashboardPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(38, 30, 38, 30)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(20)
        title_block = QVBoxLayout()
        title_block.setSpacing(5)
        title = QLabel(tr("dashboard_title"))
        title.setObjectName("pageTitle")
        welcome = QLabel(tr("dashboard_welcome", username=self.user.username))
        welcome.setObjectName("pageWelcome")
        title_block.addWidget(title)
        title_block.addWidget(welcome)
        header.addLayout(title_block)
        header.addStretch(1)
        refresh_button = QPushButton(tr("refresh"))
        refresh_button.setObjectName("refreshButton")
        refresh_button.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_button.clicked.connect(lambda: self._load_dashboard())
        header.addWidget(refresh_button)
        layout.addLayout(header)
        layout.addSpacing(26)

        metrics_grid = QGridLayout()
        metrics_grid.setContentsMargins(0, 0, 0, 0)
        metrics_grid.setHorizontalSpacing(24)
        metrics_grid.setVerticalSpacing(22)
        for index, (metric_key, label_key) in enumerate(self._METRICS):
            cell = QWidget()
            cell.setObjectName("metricCell")
            cell_layout = QVBoxLayout(cell)
            cell_layout.setContentsMargins(0, 0, 0, 0)
            cell_layout.setSpacing(5)
            label = QLabel(tr(label_key))
            label.setObjectName("metricLabel")
            value = QLabel("—")
            value.setObjectName("metricValue")
            value.setMinimumHeight(38)
            cell_layout.addWidget(label)
            cell_layout.addWidget(value)
            if metric_key == "revenue_this_month":
                note = QLabel(tr("metric_revenue_note"))
                note.setObjectName("metricNote")
                cell_layout.addWidget(note)
            self._metric_values[metric_key] = value
            metrics_grid.addWidget(cell, index // 4, index % 4)
        layout.addLayout(metrics_grid)
        layout.addSpacing(34)

        bookings_header = QHBoxLayout()
        bookings_title = QLabel(tr("recent_bookings"))
        bookings_title.setObjectName("subsectionTitle")
        bookings_header.addWidget(bookings_title)
        bookings_header.addStretch(1)
        layout.addLayout(bookings_header)
        layout.addSpacing(13)

        self.error_label = QLabel()
        self.error_label.setObjectName("dashboardError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.bookings_table = QTableWidget(0, 5)
        self.bookings_table.setObjectName("recentBookings")
        self.bookings_table.setHorizontalHeaderLabels(
            [
                tr("booking_guest"),
                tr("booking_room"),
                tr("booking_check_in"),
                tr("booking_check_out"),
                tr("booking_status"),
            ]
        )
        self.bookings_table.verticalHeader().setVisible(False)
        self.bookings_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.bookings_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.bookings_table.setShowGrid(False)
        self.bookings_table.setAlternatingRowColors(True)
        self.bookings_table.setMinimumHeight(220)
        header_view = self.bookings_table.horizontalHeader()
        header_view.setStretchLastSection(True)
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.bookings_table, 1)

        self.empty_label = QLabel(tr("no_recent_bookings"))
        self.empty_label.setObjectName("emptyState")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.hide()
        layout.addWidget(self.empty_label, 1)
        return page

    def _load_section(self, section: str) -> None:
        if section == "dashboard":
            self._load_dashboard()
        elif section in ("bookings", "employees", "rooms", "payments", "reports", "guests", "cleaning", "shifts", "settings"):
            self._pages[section].reload()
    def _load_dashboard(self) -> None:
        self.error_label.clear()
        self.error_label.hide()
        self.empty_label.hide()
        try:
            data = self._dashboard_service.load(actor=self.user)
        except AuthorizationError:
            self.access_revoked.emit()
            return
        except DashboardDataError:
            self._set_metrics_unavailable()
            self.bookings_table.setRowCount(0)
            self.error_label.setText(tr("dashboard_load_error"))
            self.error_label.show()
            return
        self._render_dashboard(data)

    def _set_metrics_unavailable(self) -> None:
        for value_label in self._metric_values.values():
            value_label.setText("—")

    def _render_dashboard(self, data: OwnerDashboardData) -> None:
        metrics = data.metrics
        for key in (
            "total_rooms",
            "available_rooms",
            "occupied_rooms",
            "reserved_rooms",
            "active_bookings",
            "total_guests",
            "total_payments",
        ):
            self._metric_values[key].setText(f"{getattr(metrics, key):,}".replace(",", " "))
        revenue = metrics.revenue_this_month
        self._metric_values["revenue_this_month"].setText(self._format_amount(revenue))

        self.bookings_table.setRowCount(len(data.recent_bookings))
        status_labels = {
            "reserved": "status_reserved",
            "checked_in": "status_checked_in",
            "checked_out": "status_checked_out",
            "cancelled": "status_cancelled",
        }
        for row_index, booking in enumerate(data.recent_bookings):
            guest_name = " ".join(
                name.strip()
                for name in (booking.guest_first_name, booking.guest_last_name)
                if name and name.strip()
            ) or "—"
            status = (
                tr(status_labels[booking.status])
                if booking.status in status_labels
                else booking.status or "—"
            )
            values = (
                guest_name,
                booking.room_number or "—",
                self._format_date(booking.check_in),
                self._format_date(booking.check_out),
                status,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column in (1, 2, 3):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.bookings_table.setItem(row_index, column, item)

        has_bookings = bool(data.recent_bookings)
        self.bookings_table.setVisible(has_bookings)
        self.empty_label.setVisible(not has_bookings)

    @staticmethod
    def _format_date(value: date | None) -> str:
        if value is None:
            return "—"
        if isinstance(value, (date, datetime)):
            return value.strftime("%d.%m.%Y")
        return str(value)

    @staticmethod
    def _format_amount(value: Decimal) -> str:
        return f"{value:,.2f}".replace(",", " ").replace(".", ",")
