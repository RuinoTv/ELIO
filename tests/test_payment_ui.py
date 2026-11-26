from dataclasses import replace
from datetime import datetime
from decimal import Decimal
import os
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QDialog

from localization import tr
from services.auth_service import AuthService
from services.booking_service import BookingDataError, BookingPayment
from services.payment_service import PaymentBalance, PaymentError
from services.permissions import AuthorizationError, Permission, RECEPTION_PERMISSIONS, ROLE_PERMISSIONS
from services.sessions import AuthenticatedUser
from tests.session_fixtures import issue_session
from tests.test_booking_actions_ui import DETAILS, SUMMARY
from ui.employee.payment_registration import PaymentRegistrationDialog
from ui.owner.bookings_page import BookingDetailsDialog, BookingsPage


BALANCE = PaymentBalance(Decimal("100"), Decimal("0"), Decimal("100"))


class PaymentUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.actor = issue_session(self, 2, "reception", "employee", 17)
        self.payments = Mock()
        self.payments.get_balance.return_value = BALANCE
        self.bookings = Mock()

    def details(self, actor=None):
        dialog = BookingDetailsDialog(
            DETAILS, actor=self.actor if actor is None else actor,
            booking_service=self.bookings, payment_service=self.payments,
        )
        self.addCleanup(dialog.close)
        return dialog

    def test_payment_button_requires_a_genuine_reception_session_and_all_permissions(self):
        self.assertIsNotNone(self.details().payment_button)
        for actor in (AuthenticatedUser(2, "reception", "employee", 17),
                      issue_session(self, 1, "owner", "owner", None),
                      issue_session(self, 3, "admin", "admin", 19),
                      issue_session(self, 2, "pending", "employee", 17, pending=True)):
            self.assertIsNone(self.details(actor).payment_button)
        with patch.dict(ROLE_PERMISSIONS, employee=RECEPTION_PERMISSIONS - {Permission.RECORD_PAYMENTS}):
            self.assertIsNone(self.details().payment_button)

    def test_form_passes_bound_booking_id_amount_and_method_and_prevents_repeat_submission(self):
        form = PaymentRegistrationDialog(self.actor, 37, BALANCE, self.payments)
        self.addCleanup(form.close)
        form.amount.setText("25,10")
        form.method.setCurrentIndex(form.method.findData("card"))

        def save(**kwargs):
            self.assertFalse(form.submit_button.isEnabled())
            form.submit()
            return 81

        self.payments.register.side_effect = save
        form.submit()
        form.submit()
        self.payments.register.assert_called_once_with(actor=self.actor, booking_id=37, amount="25,10", method="card")
        self.assertEqual(form.payment_id, 81)
        self.assertEqual(form.result(), QDialog.DialogCode.Accepted)

    def test_form_validation_error_preserves_draft(self):
        form = PaymentRegistrationDialog(self.actor, 37, BALANCE, self.payments)
        self.addCleanup(form.close)
        form.amount.setText("-1")
        self.payments.register.side_effect = PaymentError("payment_error_amount")
        form.submit()
        self.assertEqual(form.amount.text(), "-1")
        self.assertEqual(form.error.text(), tr("payment_error_amount"))
        self.assertTrue(form.submit_button.isEnabled())
        self.assertIsNone(form.payment_id)

    def test_success_refreshes_payment_history_including_initial_empty_state(self):
        dialog = self.details()
        payment = BookingPayment(81, datetime(2026, 11, 19, 15, 0), Decimal("25.10"), "card", "paid", None)
        self.bookings.get_booking_details.return_value = replace(DETAILS, payments=(payment,))
        with patch("ui.owner.bookings_page.PaymentRegistrationDialog") as form:
            form.return_value.exec.return_value = QDialog.DialogCode.Accepted
            form.return_value.payment_id = 81
            dialog.open_payment_registration()
        self.payments.get_balance.assert_called_once_with(actor=self.actor, booking_id=37)
        self.bookings.get_booking_details.assert_called_once_with(actor=self.actor, booking_id=37)
        self.assertEqual(dialog.payments_table.rowCount(), 1)
        self.assertEqual(dialog.payments_table.item(0, 1).text(), "25,10")
        self.assertEqual(dialog.payments_table.item(0, 2).text(), tr("payment_card"))
        self.assertEqual(dialog.payments_table.item(0, 3).text(), tr("payment_paid"))
        self.assertTrue(dialog.no_payments.isHidden())
        self.assertEqual(dialog.transition_notice.text(), tr("payment_registered_success", payment_id=81))

    def test_post_commit_refresh_failure_reports_saved_payment_and_prevents_retry(self):
        dialog = self.details()
        self.bookings.get_booking_details.side_effect = BookingDataError()
        with patch("ui.owner.bookings_page.PaymentRegistrationDialog") as form:
            form.return_value.exec.return_value = QDialog.DialogCode.Accepted
            form.return_value.payment_id = 81
            dialog.open_payment_registration()
            dialog.open_payment_registration()
            form.assert_called_once()
        self.assertEqual(dialog.transition_notice.text(), tr("payment_saved_refresh_failed", payment_id=81))
        self.assertFalse(dialog.payment_button.isEnabled())

    def test_cancel_does_not_refresh_or_register(self):
        dialog = self.details()
        with patch("ui.owner.bookings_page.PaymentRegistrationDialog") as form:
            form.return_value.exec.return_value = QDialog.DialogCode.Rejected
            dialog.open_payment_registration()
        self.bookings.get_booking_details.assert_not_called()
        self.payments.register.assert_not_called()

    def test_read_authorization_failure_revokes_access_and_rejects_details(self):
        dialog = self.details()
        revoked = Mock()
        dialog.access_revoked.connect(revoked)
        self.payments.get_balance.side_effect = AuthorizationError()
        dialog.open_payment_registration()
        revoked.assert_called_once()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)

    def test_form_authorization_failure_prevents_retry(self):
        form = PaymentRegistrationDialog(self.actor, 37, BALANCE, self.payments)
        self.addCleanup(form.close)
        self.payments.register.side_effect = AuthorizationError()
        revoked = Mock()
        form.access_revoked.connect(revoked)
        form.submit()
        form.submit()
        revoked.assert_called_once()
        self.payments.register.assert_called_once()
        self.assertFalse(form.submit_button.isEnabled())

    def test_logout_disables_opening_payment_registration(self):
        dialog = self.details()
        AuthService.logout(self.actor)
        dialog.open_payment_registration()
        self.payments.get_balance.assert_not_called()

    def test_bookings_page_forwards_payment_access_revocation(self):
        page = BookingsPage(self.actor, self.bookings)
        self.addCleanup(page.close)
        # Opening details passes the same service used for authorized reads.
        self.bookings.get_booking_details.return_value = DETAILS
        self.bookings.list_bookings.return_value = (SUMMARY,)
        page.reload()
        page.table.selectRow(0)
        revoked = Mock()
        page.access_revoked.connect(revoked)
        with patch("ui.owner.bookings_page.BookingDetailsDialog") as dialog:
            dialog.return_value.exec.side_effect = lambda: dialog.return_value.access_revoked.connect.call_args.args[0]()
            page.open_selected_booking()
            self.assertIs(dialog.call_args.kwargs["booking_service"], self.bookings)
        revoked.assert_called_once()
