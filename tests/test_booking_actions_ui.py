"""Reception arrival/departure controls with mocked services and genuine test sessions."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
import os
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QMessageBox

from localization import tr
from services.auth_service import AuthService
from services.booking_service import BookingDataError, BookingDetails, BookingSummary, BookingTransitionError
from services.permissions import AuthorizationError, Permission, RECEPTION_PERMISSIONS, ROLE_PERMISSIONS
from services.sessions import AuthenticatedUser
from tests.session_fixtures import issue_session
from ui.owner.bookings_page import BookingDetailsDialog, BookingsPage


SUMMARY = BookingSummary(
    37, "Test", "Guest", "101", date(2026, 11, 19), date(2026, 11, 20),
    Decimal("100"), "reserved", date(2026, 11, 18),
)
DETAILS = BookingDetails(
    37, date(2026, 11, 18), "Test", "Guest", "+7 700 000 00 00", "test@example.test",
    "101", "Economy", 1, 2, Decimal("100"), date(2026, 11, 19), date(2026, 11, 20),
    1, 0, Decimal("100"), "reserved", None, (),
)


class BookingActionsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.actor = issue_session(self, 2, "reception", "employee", 17)
        self.service = Mock()
        self.service.list_bookings.return_value = (SUMMARY,)
        self.service.get_booking_details.return_value = DETAILS
        self.page = BookingsPage(self.actor, self.service)
        self.addCleanup(self.page.close)

    def select(self, status="reserved"):
        self.service.list_bookings.return_value = (replace(SUMMARY, status=status),)
        self.page.reload()
        self.page.table.selectRow(0)

    def test_reception_buttons_follow_selection_and_booking_state(self):
        self.assertIsNotNone(self.page.check_in_button)
        self.assertIsNotNone(self.page.check_out_button)
        self.assertFalse(self.page.check_in_button.isEnabled())
        self.assertFalse(self.page.check_out_button.isEnabled())
        self.select()
        self.assertTrue(self.page.check_in_button.isEnabled())
        self.assertFalse(self.page.check_out_button.isEnabled())
        self.select("checked_in")
        self.assertFalse(self.page.check_in_button.isEnabled())
        self.assertTrue(self.page.check_out_button.isEnabled())
        for state in ("cancelled", "checked_out"):
            self.select(state)
            self.assertFalse(self.page.check_in_button.isEnabled())
            self.assertFalse(self.page.check_out_button.isEnabled())

    def test_owner_admin_forged_and_pending_sessions_have_no_transition_controls(self):
        for actor in (
            issue_session(self, 1, "owner", "owner", None),
            issue_session(self, 3, "admin", "admin", 18),
            issue_session(self, 4, "pending", "employee", 19, pending=True),
            AuthenticatedUser(2, "reception", "employee", 17),
        ):
            with self.subTest(role=actor.user_role):
                page = BookingsPage(actor, self.service)
                self.addCleanup(page.close)
                self.assertIsNone(page.check_in_button)
                self.assertIsNone(page.check_out_button)
                dialog = BookingDetailsDialog(DETAILS, actor=actor, transition_handler=Mock())
                self.addCleanup(dialog.close)
                self.assertIsNone(dialog.check_in_button)
                self.assertIsNone(dialog.check_out_button)

    def test_permission_grant_is_required_for_each_action(self):
        with patch.dict(ROLE_PERMISSIONS, employee=RECEPTION_PERMISSIONS - {Permission.CHECK_IN}):
            page = BookingsPage(self.actor, self.service)
            self.addCleanup(page.close)
            self.assertIsNone(page.check_in_button)
            self.assertIsNotNone(page.check_out_button)

    def test_confirmation_defaults_to_no_and_cancellation_does_not_write(self):
        self.select()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as confirm:
            self.page.check_in_button.click()
        self.assertEqual(confirm.call_args.args[4], QMessageBox.StandardButton.No)
        self.service.check_in.assert_not_called()
        self.assertTrue(self.page.check_in_button.isEnabled())

    def test_check_in_confirms_then_refreshes_list_and_disables_repeated_action(self):
        self.select()
        self.service.list_bookings.return_value = (replace(SUMMARY, status="checked_in"),)
        before = self.service.list_bookings.call_count
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.page.check_in_button.click()
            self.page.check_in_button.click()
        self.service.check_in.assert_called_once_with(actor=self.actor, booking_id=37)
        self.assertEqual(self.service.list_bookings.call_count, before + 1)
        self.assertFalse(self.page.check_in_button.isEnabled())
        self.assertTrue(self.page.check_out_button.isEnabled())
        self.assertEqual(self.page.reservation_notice.text(), tr("booking_check_in_success", booking_id=37))

    def test_check_out_refreshes_open_details_and_list(self):
        self.select("checked_in")
        self.service.list_bookings.return_value = (replace(SUMMARY, status="checked_out"),)
        self.service.get_booking_details.return_value = replace(DETAILS, status="checked_out")
        dialog = BookingDetailsDialog(
            replace(DETAILS, status="checked_in"), self.page, actor=self.actor,
            transition_handler=self.page._run_transition,
        )
        self.addCleanup(dialog.close)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            dialog.check_out_button.click()
        self.service.check_out.assert_called_once_with(actor=self.actor, booking_id=37)
        self.service.get_booking_details.assert_called_once_with(actor=self.actor, booking_id=37)
        self.assertEqual(dialog.status_value.text(), tr("status_checked_out"))
        self.assertEqual(dialog.transition_notice.text(), tr("booking_check_out_success", booking_id=37))
        self.assertFalse(dialog.check_in_button.isEnabled())
        self.assertFalse(dialog.check_out_button.isEnabled())
        self.assertFalse(self.page.check_out_button.isEnabled())

    def test_service_error_is_localized_without_success_or_refresh(self):
        self.select()
        before = self.service.list_bookings.call_count
        self.service.check_in.side_effect = BookingTransitionError("booking_transition_early")
        with (
            patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes),
            patch.object(QMessageBox, "warning") as warning,
        ):
            self.page.check_in_button.click()
        self.assertEqual(warning.call_args.args[2], tr("booking_transition_early"))
        self.assertEqual(self.service.list_bookings.call_count, before)
        self.assertTrue(self.page.reservation_notice.isHidden())
        self.assertTrue(self.page.check_in_button.isEnabled())

    def test_authorization_error_closes_details_and_revokes_access(self):
        self.select()
        self.service.check_in.side_effect = AuthorizationError()
        dialog = BookingDetailsDialog(
            DETAILS, self.page, actor=self.actor, transition_handler=self.page._run_transition,
        )
        self.addCleanup(dialog.close)
        revoked = Mock()
        self.page.access_revoked.connect(revoked)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            dialog.check_in_button.click()
        revoked.assert_called_once()
        self.assertEqual(dialog.result(), dialog.DialogCode.Rejected)

    def test_logout_before_action_is_denied_without_confirmation_or_service_call(self):
        self.select()
        AuthService.logout(self.actor)
        with patch.object(QMessageBox, "question") as question:
            self.page._run_transition(37, "check_in")
        question.assert_not_called()
        self.service.check_in.assert_not_called()

    def test_modal_confirmation_and_service_calls_are_protected_from_reentrancy(self):
        self.select()
        self.service.list_bookings.return_value = (replace(SUMMARY, status="checked_in"),)

        def confirm(*_):
            self.page._run_transition(37, "check_in")
            return QMessageBox.StandardButton.Yes

        def check_in(**_):
            self.assertFalse(self.page.check_in_button.isEnabled())
            self.page._run_transition(37, "check_in")

        self.service.check_in.side_effect = check_in
        with patch.object(QMessageBox, "question", side_effect=confirm) as question:
            self.page.check_in_button.click()
        question.assert_called_once()
        self.service.check_in.assert_called_once()

    def test_success_with_detail_refresh_failure_preserves_success_and_disables_stale_actions(self):
        self.select()
        self.service.list_bookings.return_value = (replace(SUMMARY, status="checked_in"),)
        self.service.get_booking_details.side_effect = BookingDataError()
        dialog = BookingDetailsDialog(
            DETAILS, self.page, actor=self.actor, transition_handler=self.page._run_transition,
        )
        self.addCleanup(dialog.close)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            dialog.check_in_button.click()
        self.assertEqual(self.page.reservation_notice.text(), tr("booking_check_in_success", booking_id=37))
        self.assertEqual(dialog.transition_notice.text(), tr("booking_transition_refresh_error"))
        self.assertFalse(dialog.check_in_button.isEnabled())
        self.assertFalse(dialog.check_out_button.isEnabled())
