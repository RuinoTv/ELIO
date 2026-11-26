from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
import os
import unittest
from unittest.mock import MagicMock, Mock, patch

import psycopg
from PySide6.QtWidgets import QApplication

from database import queries
from localization import tr
from services import owner_reports_service as reports
from services.permissions import AuthorizationError, OWNER_PERMISSIONS, Permission, ROLE_PERMISSIONS
from services.sessions import AuthenticatedUser
from tests.session_fixtures import issue_session
from ui.owner.owner_dashboard import OwnerDashboardWidget
from ui.owner.reports_page import OwnerReportsPage


START, END = date(2026, 11, 1), date(2026, 11, 30)
DATA = reports.OwnerReport(START, END, Decimal("25000.50"), 2,
    (reports.PaymentMethodTotal("cash", 1, Decimal("5000")), reports.PaymentMethodTotal("card", 1, Decimal("20000.50"))),
    3, 2, 1, (("reserved", 2), ("cancelled", 1)), 15, 450)


class OwnerReportTests(unittest.TestCase):
    def setUp(self):
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = ("owner", None, True, None, None, False, 0)
        self.connect = Mock(return_value=self.connection)
        self.service = reports.OwnerReportsService(self.connect)
        for function, value in (
            ("get_owner_report_payments", (Decimal("25000.50"), 2)),
            ("get_owner_report_methods", [("cash", 1, Decimal("5000")), ("card", 1, Decimal("20000.50"))]),
            ("get_owner_report_bookings", (3, 2, 1)), ("get_owner_report_statuses", [("reserved", 2), ("cancelled", 1)]),
            ("get_owner_report_room_nights", (15, 450)),
        ):
            self.enterContext(patch.object(reports, function, return_value=value))

    def test_report_maps_financial_methods_dates_status_and_estimated_utilization(self):
        self.assertEqual(self.service.load(actor=self.owner, start=START, end=END), DATA)
        self.assertEqual(DATA.booking_utilization.quantize(Decimal("0.01")), Decimal("3.33"))
        self.assertIn("READ ONLY", self.cursor.execute.call_args_list[0].args[0])
        reports.get_owner_report_payments.assert_called_once_with(self.cursor, START, END)

    def test_invalid_dates_are_rejected_before_connecting(self):
        for start, end in ((END, START), (None, END), (START, None), (datetime(2026, 11, 1), END)):
            with self.subTest(start=start), self.assertRaisesRegex(reports.ReportError, "reports_invalid_dates"):
                self.service.load(actor=self.owner, start=start, end=end)
        self.connect.assert_not_called()

    def test_invalid_non_owner_forged_and_revoked_sessions_are_denied(self):
        revoked = issue_session(self, 4, "revoked", "owner", None)
        from services.sessions import invalidate_session
        invalidate_session(revoked)
        for actor in (None, replace(self.owner), AuthenticatedUser(1, "owner", "owner", None), revoked,
                      issue_session(self, 2, "reception", "employee", 17),
                      issue_session(self, 3, "admin", "admin", 19)):
            with self.subTest(actor=actor), self.assertRaises(AuthorizationError):
                self.service.load(actor=actor, start=START, end=END)
        self.connect.assert_not_called()

    def test_account_state_and_each_report_permission_are_revalidated(self):
        for state in (None, ("owner", None, False, None, None, False, 0),
                      ("owner", None, True, None, None, False, 1)):
            actor = issue_session(self, 1, "owner", "owner", None)
            self.cursor.fetchone.return_value = state
            with self.assertRaises(AuthorizationError):
                self.service.load(actor=actor, start=START, end=END)
        self.cursor.fetchone.return_value = ("owner", None, True, None, None, False, 0)
        for permission in (Permission.VIEW_PAYMENTS, Permission.VIEW_BOOKINGS, Permission.VIEW_ROOMS):
            with patch.dict(ROLE_PERMISSIONS, owner=OWNER_PERMISSIONS - {permission}), self.assertRaises(AuthorizationError):
                self.service.load(actor=self.owner, start=START, end=END)
        reports.get_owner_report_payments.assert_not_called()

    def test_empty_and_zero_inventory_have_no_invented_percent(self):
        empty = replace(DATA, gross_receipts=Decimal(0), payment_count=0, methods=(), bookings_created=0,
                        scheduled_arrivals=0, scheduled_departures=0, current_statuses=(), booked_room_nights=0,
                        inventory_room_nights=0)
        self.assertTrue(empty.empty)
        self.assertIsNone(empty.booking_utilization)

    def test_database_errors_are_safe(self):
        reports.get_owner_report_payments.side_effect = psycopg.OperationalError("private")
        with self.assertRaisesRegex(reports.ReportError, "^reports_load_error$") as error:
            self.service.load(actor=self.owner, start=START, end=END)
        self.assertTrue(error.exception.__suppress_context__)

    def test_query_boundaries_paid_status_and_overlap_union(self):
        cursor = MagicMock()
        queries.get_owner_report_payments(cursor, START, END)
        sql, params = cursor.execute.call_args.args
        self.assertIn("status_platezha = 'paid'", sql)
        self.assertIn("< %s::date + 1", sql)
        self.assertEqual(params, (START, END))
        queries.get_owner_report_bookings(cursor, START, END)
        self.assertEqual(cursor.execute.call_args.args[1], (START, END) * 3)
        queries.get_owner_report_room_nights(cursor, START, END)
        sql, params = cursor.execute.call_args.args
        self.assertIn("range_agg", sql)
        self.assertIn("'[)'", sql)
        self.assertNotIn("'cancelled'", sql)
        self.assertEqual(params, (START, END, END, START, END, START))


class OwnerReportsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.service = Mock()
        self.page = OwnerReportsPage(self.owner, self.service)
        self.addCleanup(self.page.close)

    def test_metrics_tenge_methods_statuses_and_period_invalidation(self):
        self.service.load.return_value = DATA
        self.page.reload()
        self.assertIn("25", self.page.values["reports_gross"].text())
        self.assertIn("₸", self.page.values["reports_gross"].text())
        self.assertEqual(self.page.methods.rowCount(), 2)
        self.assertEqual(self.page.statuses.rowCount(), 2)
        self.assertEqual(self.page.values["reports_utilization"].text(), "3,33 %")
        self.page.end.setDate(self.page.end.date().addDays(1))
        self.assertEqual(self.page.values["reports_gross"].text(), "—")
        self.assertEqual(self.page.message.text(), tr("reports_period_changed"))

    def test_empty_errors_and_access_revocation(self):
        self.service.load.return_value = replace(DATA, payment_count=0, bookings_created=0,
            scheduled_arrivals=0, scheduled_departures=0, booked_room_nights=0, methods=(), current_statuses=())
        self.page.reload()
        self.assertEqual(self.page.message.text(), tr("reports_empty"))
        self.service.load.side_effect = reports.ReportError("reports_invalid_dates")
        self.page.reload()
        self.assertEqual(self.page.message.text(), tr("reports_invalid_dates"))
        revoked = Mock()
        self.page.access_revoked.connect(revoked)
        self.service.load.side_effect = AuthorizationError()
        self.page.reload()
        revoked.assert_called_once()
        self.assertTrue(self.page.generate.isEnabled())

    def test_reports_navigation_and_refresh(self):
        shell = OwnerDashboardWidget(self.owner)
        self.addCleanup(shell.close)
        self.assertIn("reports", shell._nav_buttons)
        self.assertIsInstance(shell._pages["reports"], OwnerReportsPage)
        with patch.object(shell._pages["reports"].service, "load", return_value=DATA) as load:
            shell._show_section("reports")
            shell._pages["reports"].generate.click()
            self.assertEqual(load.call_count, 2)

    def test_incomplete_date_input_is_rejected_without_query(self):
        self.page.start.clear()
        self.page.reload()
        self.assertEqual(self.page.message.text(), tr("reports_invalid_dates"))
        self.service.load.assert_not_called()
