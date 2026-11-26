from decimal import Decimal
import unittest
from unittest.mock import MagicMock, patch

import psycopg

from database.queries import insert_booking_payment
from services import payment_service as payments
from services.auth_service import AuthService
from services.permissions import AuthorizationError, Permission, RECEPTION_PERMISSIONS, ROLE_PERMISSIONS
from services.sessions import AuthenticatedUser
from tests.session_fixtures import issue_session


ACTIVE = ("employee", 17, True, "Receptionist", "active", False, 0)


class PaymentServiceTests(unittest.TestCase):
    def setUp(self):
        self.actor = self.issue()
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = ACTIVE
        self.connect = MagicMock(return_value=self.connection)
        self.service = payments.PaymentService(self.connect)
        self.employee = self.enterContext(patch.object(payments, "lock_employee_for_account"))
        self.total = self.enterContext(patch.object(payments, "get_payment_booking_total", return_value=Decimal("100")))
        self.totals = self.enterContext(patch.object(
            payments, "get_booking_payment_totals", return_value=(Decimal("25"), False),
        ))
        self.insert = self.enterContext(patch.object(payments, "insert_booking_payment", return_value=81))

    def issue(self, **kwargs):
        return issue_session(self, 2, "reception", "employee", 17, **kwargs)

    def register(self, amount="25,10", method="cash", booking_id=37):
        return self.service.register(actor=self.actor, booking_id=booking_id, amount=amount, method=method)

    def test_register_locks_booking_recalculates_and_commits_correct_association(self):
        self.assertEqual(self.register(), 81)
        self.employee.assert_called_once_with(self.cursor, 17, shared=True)
        self.total.assert_called_once_with(self.cursor, 37, lock=True)
        self.totals.assert_called_once_with(self.cursor, 37)
        self.insert.assert_called_once_with(self.cursor, booking_id=37, amount=Decimal("25.10"), method="cash")
        self.assertIn("FOR SHARE OF u", self.cursor.execute.call_args.args[0])
        self.connection.__exit__.assert_called_once_with(None, None, None)

    def test_balance_is_read_only_and_does_not_register_payment(self):
        balance = self.service.get_balance(actor=self.actor, booking_id=37)
        self.assertEqual(balance, payments.PaymentBalance(Decimal("100"), Decimal("25"), Decimal("75")))
        self.assertIn("READ ONLY", self.cursor.execute.call_args_list[0].args[0])
        self.total.assert_called_once_with(self.cursor, 37, lock=False)
        self.insert.assert_not_called()

    def test_amounts_reject_invalid_nonpositive_float_and_excess_precision(self):
        for value in ("", "text", "0", "-1", "NaN", "Infinity", "10000000000", "1.001", "0.001",
                      "9" * 65, True, 1.1, None, [], Decimal("NaN")):
            with self.subTest(value=value), self.assertRaisesRegex(payments.PaymentError, "payment_error_amount"):
                self.register(amount=value)
        self.connect.assert_not_called()

    def test_cash_card_online_and_exact_remaining_amount_are_accepted(self):
        for method in payments.PAYMENT_METHODS:
            with self.subTest(method=method):
                self.register(amount=Decimal("75.00"), method=method)
                self.assertEqual(self.insert.call_args.kwargs["method"], method)

    def test_invalid_method_is_rejected_before_connecting(self):
        with self.assertRaisesRegex(payments.PaymentError, "payment_error_method"):
            self.register(method="bank-transfer")
        self.connect.assert_not_called()

    def test_overpayment_and_fully_paid_booking_are_rejected(self):
        with self.assertRaisesRegex(payments.PaymentError, "payment_error_balance"):
            self.register(amount="75.01")
        self.totals.return_value = (Decimal("100"), False)
        with self.assertRaisesRegex(payments.PaymentError, "payment_error_balance"):
            self.register(amount="0.01")
        self.insert.assert_not_called()

    def test_refund_history_exposes_unknown_balance_without_uncertain_block(self):
        self.totals.return_value = (Decimal("25"), True)
        self.assertIsNone(self.service.get_balance(actor=self.actor, booking_id=37).remaining)
        self.assertEqual(self.register(amount="101"), 81)

    def test_invalid_or_missing_booking_cannot_be_paid(self):
        for booking_id in (None, True, 0, -1, "37", 2_147_483_648):
            with self.subTest(booking_id=booking_id), self.assertRaisesRegex(
                payments.PaymentError, "payment_error_booking"
            ):
                self.register(booking_id=booking_id)
        self.total.return_value = None
        with self.assertRaisesRegex(payments.PaymentError, "payment_error_booking"):
            self.register()
        self.insert.assert_not_called()

    def test_unauthorized_forged_revoked_owner_admin_and_pending_sessions(self):
        revoked = self.issue()
        AuthService.logout(revoked)
        for actor in (
            None, AuthenticatedUser(2, "reception", "employee", 17), revoked, self.issue(pending=True),
            issue_session(self, 1, "owner", "owner", None),
            issue_session(self, 3, "admin", "admin", 19),
        ):
            with self.subTest(actor=actor), self.assertRaises(AuthorizationError):
                self.service.register(actor=actor, booking_id=37, amount="10", method="card")
        self.connect.assert_not_called()

    def test_each_required_permission_is_checked(self):
        for permission in (Permission.ACCEPT_PAYMENTS, Permission.RECORD_PAYMENTS,
                           Permission.VIEW_PAYMENTS, Permission.VIEW_BOOKINGS):
            with self.subTest(permission=permission), patch.dict(
                ROLE_PERMISSIONS, employee=RECEPTION_PERMISSIONS - {permission}
            ), self.assertRaises(AuthorizationError):
                self.register()
        self.insert.assert_not_called()

    def test_live_account_employment_and_session_flags_are_rechecked(self):
        for state in (
            None, ("employee", 17, False, "Receptionist", "active", False, 0),
            ("employee", 17, True, None, None, False, 0),
            ("employee", 17, True, "Receptionist", "on_leave", False, 0),
            ("employee", 17, True, "Manager", "active", False, 0),
            ("employee", 17, True, "Receptionist", "active", True, 0),
            ("employee", 17, True, "Receptionist", "active", False, 1),
        ):
            self.cursor.fetchone.return_value = state
            with self.subTest(state=state), self.assertRaises(AuthorizationError):
                self.service.register(actor=self.issue(), booking_id=37, amount="10", method="cash")
        self.insert.assert_not_called()

    def test_write_failure_rolls_back_and_hides_database_diagnostics(self):
        self.insert.side_effect = psycopg.OperationalError("private diagnostics")
        with self.assertRaisesRegex(payments.PaymentError, "^payment_error_save$") as error:
            self.register()
        self.assertTrue(error.exception.__suppress_context__)
        self.assertIs(self.connection.__exit__.call_args.args[0], psycopg.OperationalError)

    def test_insert_query_binds_values_and_uses_server_timestamp_and_paid_status(self):
        cursor = MagicMock()
        cursor.fetchone.return_value = (81,)
        self.assertEqual(insert_booking_payment(cursor, booking_id=37, amount=Decimal("10.25"), method="card"), 81)
        sql, params = cursor.execute.call_args.args
        self.assertEqual(params, (37, Decimal("10.25"), "card"))
        self.assertIn("'paid'", sql)
        self.assertNotIn("data_platezha", sql)
