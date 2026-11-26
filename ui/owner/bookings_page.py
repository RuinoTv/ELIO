"""Shared booking reads with authorized Reception arrival and departure actions."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QListView, QVBoxLayout, QHeaderView
from localization.widgets import QComboBox, QDialog, QFormLayout, QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QWidget

from localization import tr
from services.auth_service import AuthenticatedUser
from services.booking_service import (
    BOOKING_STATUSES,
    BookingDataError,
    BookingDetails,
    BookingService,
    BookingSummary,
    BookingTransitionError,
)
from ui.theme import themed
from services.permissions import AuthorizationError, Permission, has_permission
from services.payment_service import PaymentError, PaymentService
from ui.employee.payment_registration import PaymentRegistrationDialog


class BookingsPage(QWidget):
    """Searchable booking page with Reception-only check-in and check-out."""

    access_revoked = Signal()

    _COLUMN_SORT_KEYS = {
        0: "booking_id",
        1: "guest_name",
        2: "room_number",
        3: "check_in",
        4: "check_out",
        5: "total_price",
        6: "status",
    }

    def __init__(
        self,
        user: AuthenticatedUser,
        booking_service: BookingService | None = None,
        *,
        reservation_dialog=None,
    ) -> None:
        super().__init__()
        self.user = user
        self._booking_service = booking_service or BookingService()
        self._reservation_dialog = reservation_dialog
        self._sort_by = "created_at"
        self._sort_direction = "desc"
        self._bookings: tuple[BookingSummary, ...] = ()
        self._transition_running = False

        self.setObjectName("bookingsPage")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(38, 30, 38, 30)
        layout.setSpacing(0)

        heading = QLabel(tr("bookings_title"))
        heading.setObjectName("pageTitle")
        subtitle = QLabel(tr("bookings_subtitle"))
        subtitle.setObjectName("pageWelcome")
        title_row = QHBoxLayout()
        title_row.addWidget(heading, 1)
        if reservation_dialog is not None and self._can_create_reservations():
            create = QPushButton(tr("reservation_create"))
            create.setObjectName("bookingPrimaryButton")
            create.clicked.connect(self.open_reservation)
            title_row.addWidget(create)
        layout.addLayout(title_row)
        layout.addSpacing(5)
        layout.addWidget(subtitle)
        layout.addSpacing(23)

        controls = QHBoxLayout()
        controls.setSpacing(10)
        self.search_input = QLineEdit()
        self.search_input.setObjectName("bookingSearch")
        self.search_input.setPlaceholderText(tr("booking_search_placeholder"))
        self.search_input.setClearButtonEnabled(True)
        self.search_input.returnPressed.connect(self.reload)
        controls.addWidget(self.search_input, 1)

        search_button = QPushButton(tr("search"))
        search_button.setObjectName("bookingActionButton")
        search_button.setCursor(Qt.CursorShape.PointingHandCursor)
        search_button.clicked.connect(self.reload)
        controls.addWidget(search_button)

        self.status_filter = QComboBox()
        self.status_filter.setObjectName("bookingStatusFilter")
        status_popup = QListView()
        status_popup.setObjectName("bookingStatusPopup")
        status_popup.setUniformItemSizes(True)
        status_popup.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        status_popup.setStyleSheet(
            themed("""
            QListView#bookingStatusPopup {
                background: @SURFACE@;
                color: @TEXT@;
                border: 1px solid @GOLD@;
                outline: 0;
                padding: 4px;
                font-family: Inter, 'Segoe UI', sans-serif;
            }
            QListView#bookingStatusPopup::item {
                min-height: 30px;
                padding: 5px 10px;
                color: @TEXT@;
                background: @SURFACE@;
            }
            QListView#bookingStatusPopup::item:hover {
                color: @WHITE@;
                background: @HOVER@;
            }
            QListView#bookingStatusPopup::item:selected,
            QListView#bookingStatusPopup::item:focus {
                color: @WHITE@;
                background: @ACCENT@;
                outline: 1px solid @GOLD@;
            }
            QListView#bookingStatusPopup::item:disabled {
                color: @DISABLED_TEXT@;
                background: @SURFACE@;
            }
            """)
        )
        self.status_filter.setView(status_popup)
        self.status_filter.addItem(tr("booking_status_all"), None)
        for status in BOOKING_STATUSES:
            self.status_filter.addItem(self._status_label(status), status)
        self.status_filter.currentIndexChanged.connect(self.reload)
        controls.addWidget(self.status_filter)

        refresh_button = QPushButton(tr("refresh"))
        refresh_button.setObjectName("bookingActionButton")
        refresh_button.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_button.clicked.connect(self.reload)
        controls.addWidget(refresh_button)

        self.details_button = QPushButton(tr("booking_open_details"))
        self.details_button.setObjectName("bookingPrimaryButton")
        self.details_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.details_button.setEnabled(False)
        self.details_button.clicked.connect(self.open_selected_booking)
        controls.addWidget(self.details_button)
        layout.addLayout(controls)
        self.check_in_button = self.check_out_button = None
        if self.user.user_role == "employee":
            actions = QHBoxLayout()
            actions.setSpacing(10)
            for action, permission in (("check_in", Permission.CHECK_IN), ("check_out", Permission.CHECK_OUT)):
                if not self._can_transition(permission):
                    continue
                button = QPushButton(tr("booking_" + action + "_action"))
                button.setObjectName("bookingActionButton")
                button.setEnabled(False)
                button.clicked.connect(lambda checked=False, value=action: self._transition_selected(value))
                setattr(self, action + "_button", button)
                actions.addWidget(button)
            if actions.count():
                actions.addStretch()
                layout.addSpacing(10)
                layout.addLayout(actions)
        layout.addSpacing(14)

        self.error_label = QLabel()
        self.error_label.setObjectName("bookingListError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)
        self.reservation_notice = QLabel()
        self.reservation_notice.setObjectName("workspaceMuted")
        self.reservation_notice.setWordWrap(True)
        self.reservation_notice.hide()
        layout.addWidget(self.reservation_notice)

        self.table = QTableWidget(0, 7)
        self.table.setObjectName("bookingsList")
        self.table.setHorizontalHeaderLabels(
            [
                tr("booking_id"),
                tr("booking_guest"),
                tr("booking_room"),
                tr("booking_check_in"),
                tr("booking_check_out"),
                tr("booking_total_price"),
                tr("booking_status"),
            ]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(False)
        self.table.itemSelectionChanged.connect(self._update_details_enabled)
        self.table.itemDoubleClicked.connect(lambda _item: self.open_selected_booking())
        self.table.horizontalHeader().sectionClicked.connect(self._sort_from_header)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for column in (2, 3, 4, 5, 6):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setMinimumHeight(280)
        layout.addWidget(self.table, 1)

        self.empty_label = QLabel(tr("bookings_empty"))
        self.empty_label.setObjectName("bookingsEmpty")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.hide()
        layout.addWidget(self.empty_label, 1)

        self.setStyleSheet(
            themed("""
            QWidget#bookingsPage { background: @SURFACE@; color: @TEXT@; }
            QLabel#pageTitle { color: @TEXT@; font-size: 27px; font-weight: 500; }
            QLabel#pageWelcome { color: @SECONDARY_TEXT@; font-size: 13px; }
            QLineEdit#bookingSearch, QComboBox#bookingStatusFilter {
                min-height: 38px; padding: 0 10px; color: @TEXT@;
                background: @SURFACE_2@; border: 1px solid @BORDER@; border-radius: 4px;
            }
            QComboBox#bookingStatusFilter { padding-right: 26px; }
            QLineEdit#bookingSearch:hover, QComboBox#bookingStatusFilter:hover { border-color: @ACCENT@; }
            QLineEdit#bookingSearch:focus, QComboBox#bookingStatusFilter:focus {
                border: 1px solid @GOLD@;
            }
            QLineEdit#bookingSearch:disabled, QComboBox#bookingStatusFilter:disabled {
                color: @DISABLED_TEXT@; background: @DISABLED_BG@; border-color: @BORDER@;
            }
            QComboBox#bookingStatusFilter::drop-down {
                width: 24px; border: 0; border-left: 1px solid @BORDER@;
            }
            QComboBox#bookingStatusFilter::down-arrow {
                width: 8px; height: 8px;
            }
            QPushButton#bookingActionButton, QPushButton#bookingPrimaryButton {
                min-height: 38px; padding: 0 13px; border-radius: 4px; font-size: 12px;
            }
            QPushButton#bookingActionButton {
                color: @TEXT@; background: @SURFACE_2@; border: 1px solid @BORDER@;
            }
            QPushButton#bookingActionButton:hover { background: @HOVER@; border-color: @GOLD@; }
            QPushButton#bookingActionButton:pressed { background: @ACCENT@; }
            QPushButton#bookingActionButton:disabled {
                color: @DISABLED_TEXT@; background: @DISABLED_BG@; border-color: @BORDER@;
            }
            QPushButton#bookingPrimaryButton {
                color: @TEXT@; background: @SURFACE@; border: 1px solid @ACCENT@;
            }
            QPushButton#bookingPrimaryButton:hover { color: @WHITE@; background: @HOVER@; border-color: @GOLD@; }
            QPushButton#bookingPrimaryButton:pressed { background: @ACCENT@; }
            QPushButton#bookingPrimaryButton:disabled {
                color: @DISABLED_TEXT@; background: @DISABLED_BG@; border-color: @BORDER@;
            }
            QTableWidget#bookingsList {
                background: @SURFACE_2@; alternate-background-color: @SURFACE@;
                border: 0; gridline-color: @BORDER@; color: @TEXT@;
                selection-background-color: @ACCENT@; selection-color: @WHITE@;
            }
            QHeaderView::section {
                background: @SURFACE@; color: @GOLD@; border: 0;
                border-bottom: 1px solid @ACCENT@; padding: 9px 8px; font-size: 11px;
            }
            QTableWidget::item { border-bottom: 1px solid @BORDER@; padding: 5px; }
            QLabel#bookingsEmpty { color: @SECONDARY_TEXT@; font-size: 14px; }
            QLabel#bookingListError { color: @ERROR@; font-size: 12px; }
            """)
        )

    def _can_create_reservations(self) -> bool:
        return has_permission(self.user, Permission.CREATE_BOOKINGS) and self.user.user_role == "employee"

    def open_reservation(self) -> None:
        if self._reservation_dialog is None or not self._can_create_reservations():
            return
        dialog = self._reservation_dialog(self.user, self)
        dialog.access_revoked.connect(self.access_revoked.emit)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.confirmation is not None:
                self.reload()
                self.reservation_notice.setText(tr("reservation_success", booking_id=dialog.confirmation.booking_id))
                self.reservation_notice.show()
        finally:
            dialog.deleteLater()

    def reload(self, *_args) -> None:
        self.error_label.clear()
        self.error_label.hide()
        self.reservation_notice.hide()
        self.empty_label.hide()
        self.details_button.setEnabled(False)
        self.table.clearSelection()
        try:
            self._bookings = self._booking_service.list_bookings(
                actor=self.user,
                search=self.search_input.text(),
                status=self.status_filter.currentData(),
                sort_by=self._sort_by,
                sort_direction=self._sort_direction,
            )
        except AuthorizationError:
            self.access_revoked.emit()
            return
        except BookingDataError:
            self._bookings = ()
            self.table.setRowCount(0)
            self.table.hide()
            self.error_label.setText(tr("bookings_load_error"))
            self.error_label.show()
            return

        self.table.setRowCount(len(self._bookings))
        for row_index, booking in enumerate(self._bookings):
            guest_name = self._guest_name(booking.guest_first_name, booking.guest_last_name)
            values = (
                str(booking.booking_id),
                guest_name,
                booking.room_number or "—",
                self._format_date(booking.check_in),
                self._format_date(booking.check_out),
                self._format_amount(booking.total_price),
                self._status_label(booking.status),
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, booking.booking_id)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                elif column in (2, 3, 4, 5):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row_index, column, item)

        has_rows = bool(self._bookings)
        self.table.setVisible(has_rows)
        self.empty_label.setVisible(not has_rows)

    def _sort_from_header(self, column: int) -> None:
        sort_key = self._COLUMN_SORT_KEYS.get(column)
        if sort_key is None:
            return
        if self._sort_by == sort_key:
            self._sort_direction = "asc" if self._sort_direction == "desc" else "desc"
        else:
            self._sort_by = sort_key
            self._sort_direction = "asc"
        self.table.horizontalHeader().setSortIndicator(
            column,
            Qt.SortOrder.AscendingOrder
            if self._sort_direction == "asc"
            else Qt.SortOrder.DescendingOrder,
        )
        self.table.horizontalHeader().setSortIndicatorShown(True)
        self.reload()

    def _update_details_enabled(self) -> None:
        self.details_button.setEnabled(bool(self.table.selectedItems()))
        booking = self._selected_booking()
        for button, permission, status in (
            (self.check_in_button, Permission.CHECK_IN, "reserved"),
            (self.check_out_button, Permission.CHECK_OUT, "checked_in"),
        ):
            if button is not None:
                button.setEnabled(
                    not self._transition_running and self._can_transition(permission)
                    and booking is not None and booking.status == status
                )

    def _can_transition(self, permission: Permission) -> bool:
        return self.user.user_role == "employee" and has_permission(self.user, permission)

    def _selected_booking(self) -> BookingSummary | None:
        row = self.table.currentRow()
        if self.table.selectedItems() and 0 <= row < len(self._bookings):
            return self._bookings[row]
        return None

    def _transition_selected(self, action: str) -> None:
        booking = self._selected_booking()
        if booking is not None:
            self._run_transition(booking.booking_id, action)

    def _run_transition(self, booking_id: int, action: str, dialog=None) -> None:
        permission = {"check_in": Permission.CHECK_IN, "check_out": Permission.CHECK_OUT}.get(action)
        if permission is None or self._transition_running or not self._can_transition(permission):
            return
        self._transition_running = True
        self._update_details_enabled()
        if dialog is not None:
            dialog.set_transition_busy(True)
        parent = dialog if dialog is not None else self
        try:
            confirmed = QMessageBox.question(
                parent, tr("booking_" + action + "_action"),
                tr("booking_" + action + "_confirm", booking_id=booking_id),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if confirmed != QMessageBox.StandardButton.Yes:
                return
            operation = self._booking_service.check_in if action == "check_in" else self._booking_service.check_out
            operation(actor=self.user, booking_id=booking_id)
        except AuthorizationError:
            if dialog is not None:
                dialog.reject()
            self.access_revoked.emit()
            return
        except BookingTransitionError as error:
            QMessageBox.warning(parent, tr("booking_" + action + "_action"), tr(error.code))
            return
        else:
            self.reload()
            success = tr("booking_" + action + "_success", booking_id=booking_id)
            self.reservation_notice.setText(success)
            self.reservation_notice.show()
            for row, booking in enumerate(self._bookings):
                if booking.booking_id == booking_id:
                    self.table.selectRow(row)
                    break
            if dialog is not None:
                try:
                    details = self._booking_service.get_booking_details(actor=self.user, booking_id=booking_id)
                except AuthorizationError:
                    dialog.reject()
                    self.access_revoked.emit()
                except BookingDataError:
                    dialog.transition_notice.setText(tr("booking_transition_refresh_error"))
                    dialog.disable_transition_actions()
                else:
                    if details is None:
                        dialog.transition_notice.setText(tr("booking_transition_refresh_error"))
                        dialog.disable_transition_actions()
                    else:
                        dialog.refresh_transition(details, success)
        finally:
            self._transition_running = False
            self._update_details_enabled()
            if dialog is not None:
                dialog.set_transition_busy(False)

    def open_selected_booking(self) -> None:
        selected = self.table.selectedItems()
        if not selected:
            return
        booking_id = selected[0].data(Qt.ItemDataRole.UserRole)
        if booking_id is None:
            booking_id = self.table.item(selected[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        try:
            details = self._booking_service.get_booking_details(
                actor=self.user,
                booking_id=int(booking_id),
            )
        except AuthorizationError:
            self.access_revoked.emit()
            return
        except BookingDataError:
            QMessageBox.warning(self, tr("booking_details_title", booking_id=booking_id), tr("booking_details_error"))
            return
        if details is None:
            QMessageBox.information(self, tr("booking_details_title", booking_id=booking_id), tr("booking_not_found"))
            return
        dialog = BookingDetailsDialog(
            details, self, actor=self.user, transition_handler=self._run_transition,
            booking_service=self._booking_service,
        )
        dialog.access_revoked.connect(self.access_revoked.emit)
        dialog.exec()
        dialog.deleteLater()

    @staticmethod
    def _guest_name(first_name: str | None, last_name: str | None) -> str:
        return " ".join(
            name.strip()
            for name in (first_name, last_name)
            if name and name.strip()
        ) or "—"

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

    @staticmethod
    def _status_label(status: str) -> str:
        status_keys = {
            "reserved": "status_reserved",
            "checked_in": "status_checked_in",
            "checked_out": "status_checked_out",
            "cancelled": "status_cancelled",
        }
        return tr(status_keys[status]) if status in status_keys else status


# Keep the original import available for existing callers.
OwnerBookingsPage = BookingsPage


class BookingDetailsDialog(QDialog):
    """Booking details with optional authorized Reception transition actions."""

    access_revoked = Signal()

    def __init__(
        self, booking: BookingDetails, parent: QWidget | None = None, *, actor=None,
        transition_handler=None, booking_service=None, payment_service=None,
    ) -> None:
        super().__init__(parent)
        self._booking = booking
        self._actor = actor
        self._transition_busy = False
        self._transition_refresh_failed = False
        self._booking_service = booking_service if booking_service is not None else BookingService()
        self._payment_service = payment_service if payment_service is not None else PaymentService()
        self._payment_running = self._payment_refresh_failed = False
        self.setObjectName("bookingDetailsDialog")
        self.setWindowTitle(tr("booking_details_title", booking_id=booking.booking_id))
        self.setMinimumSize(760, 600)
        self.resize(850, 720)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(12)
        title = QLabel(tr("booking_details_title", booking_id=booking.booking_id))
        title.setObjectName("detailsTitle")
        layout.addWidget(title)

        form = QFormLayout()
        form.setHorizontalSpacing(28)
        form.setVerticalSpacing(8)
        self._add_detail(form, "booking_created", self._format_date(booking.created_at))
        self._add_detail(
            form,
            "booking_guest",
            BookingsPage._guest_name(booking.guest_first_name, booking.guest_last_name),
        )
        self._add_detail(form, "guest_phone", booking.guest_phone or "—")
        self._add_detail(form, "guest_email", booking.guest_email or "—")
        category_key = {
            "Economy": "room_category_economy",
            "Business": "room_category_business",
            "Luxury": "room_category_luxury",
        }.get(booking.room_category or "")
        room_description = tr("room_details", room=booking.room_number or "—", category=(
            tr(category_key) if category_key else booking.room_category or "—"
        ), floor=booking.room_floor if booking.room_floor is not None else "—", capacity=(
            booking.room_capacity if booking.room_capacity is not None else "—"
        ))
        self._add_detail(form, "booking_room", room_description)
        self._add_detail(form, "room_nightly_rate", self._format_amount(booking.room_nightly_rate))
        self._add_detail(form, "booking_check_in", self._format_date(booking.check_in))
        self._add_detail(form, "booking_check_out", self._format_date(booking.check_out))
        self._add_detail(form, "booking_party", tr(
            "booking_party_value", adults=booking.adults, children=booking.children
        ))
        self._add_detail(form, "booking_total_price", self._format_amount(booking.total_price))
        self.status_value = self._add_detail(form, "booking_status", BookingsPage._status_label(booking.status))
        self._add_detail(form, "booking_special_wishes", booking.special_wishes or "—")
        layout.addLayout(form)

        payments_heading = QLabel(tr("booking_payments"))
        payments_heading.setObjectName("detailsSectionTitle")
        payment_header = QHBoxLayout()
        payment_header.addWidget(payments_heading, 1)
        self.payment_button = None
        if self._can_register_payment():
            self.payment_button = QPushButton(tr("payment_register"))
            self.payment_button.setMinimumHeight(34)
            self.payment_button.setAutoDefault(False)
            self.payment_button.clicked.connect(self.open_payment_registration)
            payment_header.addWidget(self.payment_button)
        layout.addLayout(payment_header)
        self.payments_table = QTableWidget(0, 5)
        self.payments_table.setObjectName("bookingPayments")
        self.payments_table.setHorizontalHeaderLabels(
            [
                tr("payment_date"),
                tr("payment_amount"),
                tr("payment_method"),
                tr("payment_status"),
                tr("payment_transaction"),
            ]
        )
        self.payments_table.verticalHeader().setVisible(False)
        self.payments_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.payments_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.payments_table.setShowGrid(False)
        self.payments_table.setAlternatingRowColors(True)
        self.payments_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.payments_table, 1)
        self.no_payments = QLabel(tr("booking_no_payments"))
        self.no_payments.setObjectName("detailsEmpty")
        layout.addWidget(self.no_payments, 1)
        self._render_payments()

        self.transition_notice = QLabel()
        self.transition_notice.setWordWrap(True)
        self.transition_notice.setTextFormat(Qt.TextFormat.PlainText)
        self.transition_notice.setObjectName("detailsEmpty")
        layout.addWidget(self.transition_notice)
        actions = QHBoxLayout()
        self.check_in_button = self.check_out_button = None
        if actor is not None and actor.user_role == "employee" and transition_handler is not None:
            for action, permission in (("check_in", Permission.CHECK_IN), ("check_out", Permission.CHECK_OUT)):
                if has_permission(actor, permission):
                    button = QPushButton(tr("booking_" + action + "_action"))
                    button.setMinimumHeight(38)
                    button.setAutoDefault(False)
                    button.clicked.connect(
                        lambda checked=False, value=action: transition_handler(self._booking.booking_id, value, self)
                    )
                    setattr(self, action + "_button", button)
                    actions.addWidget(button)
        actions.addStretch()
        close_button = QPushButton(tr("close"))
        close_button.setObjectName("detailsCloseButton")
        close_button.clicked.connect(self.accept)
        actions.addWidget(close_button)
        layout.addLayout(actions)
        self.set_transition_busy(False)
        self.setStyleSheet(
            themed("""
            QDialog#bookingDetailsDialog { background: @APP_BG@; color: @TEXT@;
                font-family: Inter, 'Segoe UI', sans-serif; }
            QLabel#detailsTitle { color: @WHITE@; font-size: 22px; font-weight: 500; }
            QLabel#detailsSectionTitle { color: @GOLD@; font-size: 16px; font-weight: 600; }
            QLabel#detailLabel { color: @SECONDARY_TEXT@; font-size: 12px; }
            QLabel#detailValue { color: @TEXT@; font-size: 13px; }
            QTableWidget#bookingPayments {
                background: @SURFACE_2@; alternate-background-color: @SURFACE@;
                border: 0; gridline-color: @BORDER@; color: @TEXT@;
                selection-background-color: @ACCENT@; selection-color: @WHITE@;
            }
            QTableWidget#bookingPayments::item { color: @TEXT@; padding: 6px; }
            QTableWidget#bookingPayments::item:selected {
                color: @WHITE@; background: @ACCENT@;
            }
            QHeaderView::section {
                background: @SURFACE@; color: @GOLD@; border: 0;
                border-bottom: 1px solid @ACCENT@; padding: 9px 7px;
                font-size: 11px; font-weight: 600;
            }
            QPushButton#detailsCloseButton {
                min-height: 38px; min-width: 92px; padding: 0 17px;
                color: @APP_BG@; background: @GOLD@; border: 1px solid @GOLD@;
                border-radius: 4px; font-size: 12px; font-weight: 600;
            }
            QPushButton#detailsCloseButton:hover {
                color: @APP_BG@; background: @WHITE@; border-color: @WHITE@;
            }
            QPushButton#detailsCloseButton:pressed {
                color: @WHITE@; background: @ACCENT@; border-color: @ACCENT@;
            }
            QPushButton#detailsCloseButton:focus { border: 1px solid @WHITE@; }
            QPushButton#detailsCloseButton:disabled {
                color: @DISABLED_TEXT@; background: @DISABLED_BG@; border-color: @BORDER@;
            }
            QLabel#detailsEmpty { color: @SECONDARY_TEXT@; font-size: 13px; }
            """)
        )

    def set_transition_busy(self, busy: bool) -> None:
        self._transition_busy = busy
        if self.payment_button is not None:
            self.payment_button.setEnabled(
                not busy and not self._payment_running and not self._payment_refresh_failed
                and self._can_register_payment()
            )
        for button, permission, status in (
            (self.check_in_button, Permission.CHECK_IN, "reserved"),
            (self.check_out_button, Permission.CHECK_OUT, "checked_in"),
        ):
            if button is not None:
                button.setEnabled(
                    not busy and not self._transition_refresh_failed and self._booking.status == status
                    and self._actor.user_role == "employee" and has_permission(self._actor, permission)
                )

    def disable_transition_actions(self) -> None:
        self._transition_refresh_failed = True
        self.set_transition_busy(self._transition_busy)

    def refresh_transition(self, booking: BookingDetails, message: str) -> None:
        self._booking = booking
        self._transition_refresh_failed = False
        self.status_value.setText(BookingsPage._status_label(booking.status))
        self.transition_notice.setText(message)
        self._render_payments()
        self.set_transition_busy(self._transition_busy)

    def _can_register_payment(self):
        return self._actor is not None and self._actor.user_role == "employee" and all(
            has_permission(self._actor, permission) for permission in (
                Permission.ACCEPT_PAYMENTS, Permission.RECORD_PAYMENTS,
                Permission.VIEW_PAYMENTS, Permission.VIEW_BOOKINGS,
            )
        )

    def _render_payments(self):
        self.payments_table.setRowCount(len(self._booking.payments))
        for row, payment in enumerate(self._booking.payments):
            values = (
                self._format_datetime(payment.payment_date), self._format_amount(payment.amount),
                self._payment_method(payment.method), self._payment_status(payment.status),
                payment.transaction_number or "—",
            )
            for column, value in enumerate(values):
                self.payments_table.setItem(row, column, QTableWidgetItem(value))
        self.payments_table.setVisible(bool(self._booking.payments))
        self.no_payments.setVisible(not self._booking.payments)

    def _payment_access_revoked(self):
        self.reject()
        self.access_revoked.emit()

    def open_payment_registration(self):
        if self._payment_running or self._payment_refresh_failed or not self._can_register_payment():
            return
        self._payment_running = True
        self.set_transition_busy(True)
        try:
            balance = self._payment_service.get_balance(actor=self._actor, booking_id=self._booking.booking_id)
            form = PaymentRegistrationDialog(
                self._actor, self._booking.booking_id, balance, self._payment_service, self,
            )
            form.access_revoked.connect(self._payment_access_revoked)
            try:
                if form.exec() != QDialog.DialogCode.Accepted or form.payment_id is None:
                    return
                payment_id = form.payment_id
            finally:
                form.deleteLater()
            try:
                details = self._booking_service.get_booking_details(
                    actor=self._actor, booking_id=self._booking.booking_id,
                )
            except BookingDataError:
                details = None
            if details is None:
                self._payment_refresh_failed = True
                self.transition_notice.setText(tr("payment_saved_refresh_failed", payment_id=payment_id))
            else:
                self.refresh_transition(details, tr("payment_registered_success", payment_id=payment_id))
        except AuthorizationError:
            self._payment_access_revoked()
        except PaymentError as error:
            self.transition_notice.setText(tr(error.code))
        finally:
            self._payment_running = False
            self.set_transition_busy(False)

    @staticmethod
    def _add_detail(form: QFormLayout, label_key: str, value: str) -> QLabel:
        label = QLabel(tr(label_key))
        label.setObjectName("detailLabel")
        value_label = QLabel(value)
        value_label.setObjectName("detailValue")
        value_label.setWordWrap(True)
        form.addRow(label, value_label)
        return value_label

    @staticmethod
    def _format_date(value: date | None) -> str:
        if value is None:
            return "—"
        if isinstance(value, (date, datetime)):
            return value.strftime("%d.%m.%Y")
        return str(value)

    @staticmethod
    def _format_datetime(value: datetime | None) -> str:
        if value is None:
            return "—"
        if isinstance(value, datetime):
            return value.strftime("%d.%m.%Y %H:%M")
        return str(value)

    @staticmethod
    def _format_amount(value: Decimal) -> str:
        return f"{value:,.2f}".replace(",", " ").replace(".", ",")

    @staticmethod
    def _payment_method(method: str) -> str:
        return tr({"cash": "payment_cash", "card": "payment_card", "online": "payment_online"}.get(method, "payment_unknown"))

    @staticmethod
    def _payment_status(status: str) -> str:
        return tr({"pending": "payment_pending", "paid": "payment_paid", "refunded": "payment_refunded"}.get(status, "payment_unknown"))
