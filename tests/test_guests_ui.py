from datetime import date
import os
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QTableWidget

from localization import tr
from main import ApplicationController
from services.guest_service import GuestBooking, GuestDetails, GuestSummary
from services.permissions import AuthorizationError
from tests.session_fixtures import empty_reception_overview, issue_session
from ui.employee.guest_registration import GuestRegistrationDialog
from ui.employee.guests_page import GuestDetailsDialog, GuestsPage
from ui.theme import apply_theme


class GuestsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.actor = issue_session(self, 2, "reception", "employee", 17)
        self.service = Mock()

    def test_registration_ignores_reentrant_and_repeat_submission(self):
        dialog = GuestRegistrationDialog(self.actor, self.service)
        values = ("Алия", "Омарова", "01.01.1990", "+77001234567", "guest@example.test",
                  "document", "Казахстан", "Алматы")
        for field, value in zip(dialog.fields.values(), values, strict=True):
            field.setText(value)

        def insert(**kwargs):
            self.assertFalse(dialog.submit_button.isEnabled())
            dialog.submit()
            return 17

        self.service.register.side_effect = insert
        dialog.submit()
        dialog.submit()
        self.service.register.assert_called_once()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.fields["document_number"].text(), "")

    def test_success_refreshes_directory_and_displays_confirmation(self):
        page = GuestsPage(self.actor, self.service)
        guest = GuestSummary(7, "Алия", "Омарова", "+7 700 123 45 67",
                             "guest@example.test", date(2026, 1, 1))
        self.service.list_guests.return_value = ((guest,), False)
        with patch("ui.employee.guests_page.GuestRegistrationDialog") as dialog:
            dialog.return_value.exec.return_value = QDialog.DialogCode.Accepted
            dialog.return_value.guest_id = 7
            page.open_registration()
        self.service.list_guests.assert_called_once_with(actor=self.actor, search="", after_id=None)
        self.assertEqual(page.table.item(0, 1).text(), guest.full_name)
        self.assertEqual(page.message.text(), tr("guest_registered_success", guest_id=7))

    def test_reception_navigation_to_revoked_guests_returns_to_login(self):
        controller = ApplicationController(self.app)
        self.addCleanup(controller.login_window.close)
        with (
            patch("ui.employee.reception_workspace.verify_reception_access"),
            patch("services.reception_dashboard_service.ReceptionDashboardService.load",
                  return_value=empty_reception_overview()),
        ):
            controller._on_authenticated(self.actor)
        shell = controller.panel_window.centralWidget()
        with patch("services.guest_service.GuestService.list_guests", side_effect=AuthorizationError):
            shell._show_section("guests")
        self.assertIsNone(controller.panel_window)
        self.assertIsNone(controller.authenticated_user)
        self.assertEqual(controller.login_window.error_label.text(), tr("session_access_revoked"))

    def guest_details_dialog(self, booking_count):
        stylesheet = self.app.styleSheet()
        self.addCleanup(self.app.setStyleSheet, stylesheet)
        apply_theme(self.app)
        summary = GuestSummary(7, "Алия", "Омарова", "+7 700 123 45 67",
                               "guest@example.test", date(2026, 1, 1))
        bookings = tuple(
            GuestBooking(index, "202", date(2026, 1, 4), date(2026, 1, 6), "reserved")
            for index in range(1, booking_count + 1)
        )
        dialog = GuestDetailsDialog(
            GuestDetails(summary, date(1990, 1, 1), "Казахстан", "Алматы", bookings)
        )
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        return dialog

    def test_guest_history_shows_several_rows_and_grows_with_dialog(self):
        dialog = self.guest_details_dialog(20)
        table = dialog.findChild(QTableWidget)
        row_height = table.rowHeight(0)
        self.assertGreaterEqual(table.viewport().height(), 5 * row_height)
        self.assertEqual(table.rowCount(), 20)
        self.assertEqual(table.columnCount(), 5)
        self.assertTrue(table.verticalScrollBar().isVisible())
        original_height = table.viewport().height()
        dialog.resize(dialog.width(), dialog.height() + 120)
        self.app.processEvents()
        self.assertGreaterEqual(table.viewport().height(), original_height + 100)
        table.scrollToBottom()
        self.app.processEvents()
        self.assertEqual(table.verticalScrollBar().value(), table.verticalScrollBar().maximum())
        self.assertTrue(table.viewport().rect().contains(table.visualItemRect(table.item(19, 0))))

        dialog.resize(dialog.width(), 480)
        self.app.processEvents()
        self.assertGreaterEqual(table.viewport().height(), 4 * row_height)
        close = next(button for button in dialog.findChildren(QPushButton) if button.text() == tr("close"))
        self.assertTrue(dialog.rect().contains(close.geometry()))
        for label in dialog.findChildren(QLabel):
            self.assertTrue(dialog.rect().contains(label.geometry()))

    def test_guest_without_history_has_accessible_empty_state(self):
        dialog = self.guest_details_dialog(0)
        self.assertIsNone(dialog.findChild(QTableWidget))
        empty = next(label for label in dialog.findChildren(QLabel) if label.text() == tr("guest_no_bookings"))
        self.assertTrue(empty.isVisible())
        self.assertTrue(dialog.rect().contains(empty.geometry()))
        close = next(button for button in dialog.findChildren(QPushButton) if button.text() == tr("close"))
        close.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
