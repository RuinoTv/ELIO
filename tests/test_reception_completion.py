from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
import os
import unittest
from unittest.mock import MagicMock, Mock, patch

import psycopg
from PySide6.QtWidgets import QApplication, QMessageBox

from database import queries
from localization import tr
from services import room_service
from services.payment_service import PaymentError, PaymentService, PaymentSummary
from services.permissions import AuthorizationError, Permission, RECEPTION_PERMISSIONS, ROLE_PERMISSIONS
from services.reception_dashboard_service import (
    ReceptionDashboardError, ReceptionDashboardService, ReceptionOverview, UpcomingReservation,
)
from services.room_service import CleaningError, RoomService, RoomSummary
from tests.session_fixtures import issue_session
from tests.test_booking_actions_ui import DETAILS
from ui.employee.payments_page import PaymentsPage
from ui.employee.reception_dashboard import ReceptionDashboardPage
from ui.employee.reception_workspace import ReceptionWorkspace
from ui.employee.rooms_page import RoomsPage


ACTIVE = ("employee", 17, True, "Receptionist", "active", False, 0)
ROOM = (3, "103", "Economy", 1, 3, Decimal("100"), "cleaning")
OVERVIEW = ReceptionOverview(date(2026, 11, 19), 2, 1, 4, 5, 3, (
    UpcomingReservation(7, "Test", "Guest", "103", date(2026, 11, 20), date(2026, 11, 21)),
))
PAYMENT = PaymentSummary(8, 7, "Test", "Guest", Decimal("25"), "card", "paid", datetime(2026, 11, 19, 15))


class ReceptionCompletionServiceTests(unittest.TestCase):
    def setUp(self):
        self.actor = issue_session(self, 2, "reception", "employee", 17)
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = ACTIVE
        self.connect = Mock(return_value=self.connection)
        self.service = RoomService(self.connect)
        self.enterContext(patch.object(room_service, "lock_employee_for_account"))
        self.room = self.enterContext(patch.object(room_service, "get_reservation_room", return_value=ROOM))
        self.conflict = self.enterContext(patch.object(room_service, "room_has_current_reservation", return_value=False))
        self.jobs = self.enterContext(patch.object(room_service, "lock_open_cleaning_jobs", return_value=[]))
        self.record = self.enterContext(patch.object(room_service, "record_cleaning_completion"))
        self.available = self.enterContext(patch.object(room_service, "make_cleaned_room_available", return_value=True))

    def complete(self):
        self.service.complete_cleaning(actor=self.actor, room_id=3)

    def test_completion_locks_room_records_work_and_commits(self):
        self.complete()
        self.room.assert_called_once_with(self.cursor, 3, lock=True)
        self.record.assert_called_once_with(self.cursor, 3, 17, None)
        self.available.assert_called_once_with(self.cursor, 3)
        self.connection.__exit__.assert_called_once_with(None, None, None)

    def test_existing_job_is_reused(self):
        self.jobs.return_value = [(29,)]
        self.complete()
        self.record.assert_called_once_with(self.cursor, 3, 17, 29)

    def test_invalid_repeated_conflicting_and_ambiguous_completion_are_rejected(self):
        for status in ("available", "occupied", "maintenance", "reserved"):
            self.room.return_value = (*ROOM[:-1], status)
            with self.subTest(status=status), self.assertRaisesRegex(CleaningError, "cleaning_invalid"):
                self.complete()
        self.room.return_value = ROOM
        self.conflict.return_value = True
        with self.assertRaisesRegex(CleaningError, "cleaning_conflict"):
            self.complete()
        self.conflict.return_value = False
        self.jobs.return_value = [(1,), (2,)]
        with self.assertRaisesRegex(CleaningError, "cleaning_multiple_jobs"):
            self.complete()
        self.record.assert_not_called()
        self.available.assert_not_called()

    def test_missing_permission_and_invalid_sessions_cannot_complete(self):
        with self.assertRaises(AuthorizationError):
            self.service.complete_cleaning(actor=None, room_id=3)
        with patch.dict(ROLE_PERMISSIONS, employee=RECEPTION_PERMISSIONS - {Permission.COMPLETE_CLEANING}):
            with self.assertRaises(AuthorizationError):
                self.complete()
        self.connect.assert_not_called()
        self.cursor.fetchone.return_value = ("employee", 17, False, "Receptionist", "active", False, 0)
        with self.assertRaises(AuthorizationError):
            self.complete()
        self.record.assert_not_called()

    def test_completion_failure_rolls_back_record_and_room(self):
        self.available.side_effect = psycopg.OperationalError("internal")
        with self.assertRaisesRegex(CleaningError, "cleaning_save_error"):
            self.complete()
        self.record.assert_called_once()
        self.assertIs(self.connection.__exit__.call_args.args[0], psycopg.OperationalError)

    def test_dashboard_reads_metrics_and_upcoming_under_authorization(self):
        with (
            patch("services.reception_dashboard_service.get_reception_overview", return_value=(
                OVERVIEW.hotel_date, 2, 1, 4, 5, 3,
            )),
            patch("services.reception_dashboard_service.list_reception_upcoming", return_value=[
                (7, "Test", "Guest", "103", date(2026, 11, 20), date(2026, 11, 21)),
            ]),
        ):
            self.assertEqual(ReceptionDashboardService(self.connect).load(actor=self.actor), OVERVIEW)
        self.assertIn("READ ONLY", self.cursor.execute.call_args_list[0].args[0])
        self.cursor.fetchone.return_value = None
        with self.assertRaises(AuthorizationError):
            ReceptionDashboardService(self.connect).load(actor=self.actor)

    def test_payment_directory_requires_view_access_and_binds_filter_and_page(self):
        self.cursor.fetchall.return_value = [(8, 7, "Test", "Guest", Decimal("25"), "card", "paid", PAYMENT.payment_date)]
        service = PaymentService(self.connect)
        # Directory reads do not require payment-registration grants.
        with patch.dict(ROLE_PERMISSIONS, employee=RECEPTION_PERMISSIONS - {
            Permission.ACCEPT_PAYMENTS, Permission.RECORD_PAYMENTS,
        }):
            self.assertEqual(service.list_payments(actor=self.actor, status="paid", page=1), ((PAYMENT,), False))
        sql, params = self.cursor.execute.call_args.args
        self.assertEqual(params, ("paid", "paid", 31, 30))
        self.assertIn("WHERE", sql)
        for status, page in (("invalid", 0), (None, -1)):
            with self.assertRaises(PaymentError):
                service.list_payments(actor=self.actor, status=status, page=page)
        self.cursor.fetchone.return_value = None
        with self.assertRaises(AuthorizationError):
            service.list_payments(actor=self.actor)

    def test_cleaning_conflict_query_uses_half_open_dates_and_checked_in_status(self):
        queries.room_has_current_reservation(self.cursor, 3)
        sql, params = self.cursor.execute.call_args.args
        self.assertEqual(params, (3,))
        self.assertIn("data_viezda > CURRENT_DATE", sql)
        self.assertIn("status_broni = 'checked_in'", sql)


class ReceptionCompletionUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.actor = issue_session(self, 2, "reception", "employee", 17)
        self.service = Mock()

    def test_cleaning_confirmation_refresh_and_repeated_button_state(self):
        page = RoomsPage(self.actor, self.service)
        self.addCleanup(page.close)
        cleaning = RoomSummary(*ROOM)
        self.service.list_rooms.return_value = ((cleaning,), False)
        page.reload()
        page.table.selectRow(0)
        self.assertTrue(page.cleaning_button.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            page.cleaning_button.click()
        self.service.complete_cleaning.assert_not_called()
        self.service.list_rooms.return_value = ((replace(cleaning, status="available"),), False)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            page.cleaning_button.click()
        self.service.complete_cleaning.assert_called_once_with(actor=self.actor, room_id=3)
        self.assertEqual(page.table.item(0, 5).text(), tr("room_status_available"))
        self.assertFalse(page.cleaning_button.isEnabled())
        self.assertEqual(page.message.text(), tr("cleaning_success", room="103"))

    def test_dashboard_renders_real_values_empty_error_and_revoked_states(self):
        page = ReceptionDashboardPage(self.actor, self.service)
        self.addCleanup(page.close)
        self.service.load.return_value = OVERVIEW
        page.reload()
        self.assertEqual(page.metrics["arrivals"].text(), "2")
        self.assertEqual(page.metrics["available"].text(), "5")
        self.assertEqual(page.table.item(0, 1).text(), "Guest Test")
        self.service.load.return_value = replace(OVERVIEW, reservations=(), upcoming=0)
        page.reload()
        self.assertEqual(page.message.text(), tr("reception_no_upcoming"))
        self.service.load.side_effect = ReceptionDashboardError("reception_overview_error")
        page.reload()
        self.assertEqual(page.metrics["available"].text(), "—")
        revoked = Mock()
        page.access_revoked.connect(revoked)
        self.service.load.side_effect = AuthorizationError()
        page.reload()
        revoked.assert_called_once()

    def test_payments_filter_pagination_open_booking_and_refresh(self):
        booking_service = Mock()
        booking_service.get_booking_details.return_value = DETAILS
        page = PaymentsPage(self.actor, self.service, booking_service)
        self.addCleanup(page.close)
        self.service.list_payments.return_value = ((PAYMENT,), True)
        page.reload()
        self.assertEqual(page.table.item(0, 3).text(), "25,00")
        page.next.click()
        self.assertEqual(self.service.list_payments.call_args.kwargs["page"], 1)
        page.status.setCurrentIndex(page.status.findData("paid"))
        self.assertEqual(self.service.list_payments.call_args.kwargs, {"actor": self.actor, "status": "paid", "page": 0})
        page.table.selectRow(0)
        before = self.service.list_payments.call_count
        with patch("ui.employee.payments_page.BookingDetailsDialog") as dialog:
            page.open_booking()
            self.assertIs(dialog.call_args.kwargs["payment_service"], self.service)
        booking_service.get_booking_details.assert_called_once_with(actor=self.actor, booking_id=7)
        self.assertEqual(self.service.list_payments.call_count, before + 1)
        self.service.list_payments.return_value = ((), False)
        page.reload()
        self.assertEqual(page.message.text(), tr("payments_empty"))
        self.service.list_payments.side_effect = PaymentError("payment_error_load")
        page.reload()
        self.assertEqual(page.message.text(), tr("payment_error_load"))

    def test_navigation_refreshes_dashboard_and_payment_page(self):
        with patch("ui.employee.reception_workspace.verify_reception_access"):
            shell = ReceptionWorkspace(self.actor)
        self.addCleanup(shell.close)
        with patch.object(shell._pages["dashboard"], "reload") as load:
            shell._show_section("dashboard")
            load.assert_called_once()
        self.assertIsInstance(shell._pages["payments"], PaymentsPage)
        with patch.object(shell._pages["payments"], "reload") as load:
            shell._show_section("payments")
            load.assert_called_once()
