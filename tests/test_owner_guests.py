"""Owner guest authorization, query mapping and UI regression tests; no live database."""

from dataclasses import replace
from datetime import date
import os
import unittest
from unittest.mock import MagicMock, Mock, patch

import psycopg
from PySide6.QtWidgets import QApplication, QDialog, QPushButton

from localization import tr
from services.auth_service import AuthService
from services.guest_service import (
    BOOKING_HISTORY_LIMIT, PAGE_SIZE, GuestBooking, GuestDetails, GuestError,
    GuestRegistration, GuestSummary,
)
from services.owner_workspace_service import OwnerGuestService
from services.permissions import AuthorizationError, OWNER_PERMISSIONS, Permission, ROLE_PERMISSIONS
from services.sessions import AuthenticatedUser
from tests.session_fixtures import issue_session
from ui.employee.guest_registration import GuestRegistrationDialog
from ui.employee.guests_page import GuestsPage
from ui.owner.guests_page import OwnerGuestsPage
from ui.owner.owner_dashboard import OwnerDashboardWidget


OWNER = ("owner", None, True, None, None, False, 0)
SUMMARY = (7, "Алия", "Омарова", "+7 700 123 45 67", "guest@example.test", date(2026, 1, 1))
GUEST = GuestRegistration(" Алия ", "Омарова", date(1990, 1, 1), "+77001234567",
                          "guest@example.test", "test-document", "Казахстан", "Алматы")
DETAILS = GuestDetails(GuestSummary(*SUMMARY), date(1990, 1, 1), "Казахстан", "Алматы", (
    GuestBooking(3, "201", date(2026, 1, 4), date(2026, 1, 6), "cancelled"),
))


class OwnerGuestServiceTests(unittest.TestCase):
    def setUp(self):
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = OWNER
        self.connect = Mock(return_value=self.connection)
        self.service = OwnerGuestService(self.connect)

    def operations(self, actor):
        return (
            lambda: self.service.list_guests(actor=actor),
            lambda: self.service.get_details(actor=actor, guest_id=7),
        )

    def test_listing_maps_models_and_keyset_pagination(self):
        self.cursor.fetchall.return_value = [(index, *SUMMARY[1:]) for index in range(8, 39)]
        guests, more = self.service.list_guests(actor=self.owner, after_id=7)
        self.assertEqual(len(guests), PAGE_SIZE)
        self.assertEqual(guests[0], GuestSummary(8, *SUMMARY[1:]))
        self.assertTrue(more)
        self.assertEqual(self.cursor.execute.call_args.args[1][:2], (7, 7))
        self.assertEqual(self.cursor.execute.call_args.args[1][-1], PAGE_SIZE + 1)
        self.assertIn("READ ONLY", self.cursor.execute.call_args_list[0].args[0])
        self.assertEqual(self.cursor.execute.call_args_list[1].args[1], (self.owner.user_id,))
        self.assertNotIn("nomer_dokumenta", self.cursor.execute.call_args.args[0])

    def test_name_phone_email_searches_are_normalized_bound_and_wildcards_escaped(self):
        self.cursor.fetchall.return_value = []
        for search in ("  Алия   Омарова ", "+7 700 123 45 67", "guest@example.test", "x!'_%"):
            with self.subTest(search=search):
                self.service.list_guests(actor=self.owner, search=search)
                sql, params = self.cursor.execute.call_args.args
                normalized = " ".join(search.split())
                pattern = "%" + normalized.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
                self.assertNotIn(normalized, sql)
                self.assertEqual(params, (None, None, normalized, *([pattern] * 6), 31))
                for expression in ("imya ILIKE", "familiya ILIKE", "telefon ILIKE", "pochta ILIKE"):
                    self.assertIn(expression, sql)

    def test_details_include_booking_history_without_document_number(self):
        self.cursor.fetchone.side_effect = [OWNER, (*SUMMARY, date(1990, 1, 1), "Казахстан", "Алматы")]
        self.cursor.fetchall.return_value = [(3, "201", date(2026, 1, 4), date(2026, 1, 6), "cancelled")]
        self.assertEqual(self.service.get_details(actor=self.owner, guest_id=7), DETAILS)
        self.assertNotIn("nomer_dokumenta", self.cursor.execute.call_args_list[-2].args[0])
        self.assertEqual(self.cursor.execute.call_args.args[1], (7, BOOKING_HISTORY_LIMIT))
        self.assertFalse(hasattr(DETAILS, "document_number"))

    def test_guest_without_bookings(self):
        self.cursor.fetchone.side_effect = [OWNER, (*SUMMARY, date(1990, 1, 1), "Казахстан", "Алматы")]
        self.cursor.fetchall.return_value = []
        details = self.service.get_details(actor=self.owner, guest_id=7)
        self.assertEqual(details.bookings, ())
        self.assertEqual(details.summary, GuestSummary(*SUMMARY))

    def test_empty_directory_and_missing_guest(self):
        self.cursor.fetchall.return_value = []
        self.assertEqual(self.service.list_guests(actor=self.owner), ((), False))
        self.cursor.fetchone.side_effect = [OWNER, None]
        self.cursor.fetchall.reset_mock()
        self.assertIsNone(self.service.get_details(actor=self.owner, guest_id=7))
        self.cursor.fetchall.assert_not_called()

    def test_non_owner_forged_pending_and_revoked_sessions_rejected_before_connection(self):
        revoked = issue_session(self, 4, "revoked", "owner", None)
        AuthService.logout(revoked)
        for actor in (
            None, object(), AuthenticatedUser(1, "owner", "owner", None), replace(self.owner), revoked,
            issue_session(self, 2, "reception", "employee", 17),
            issue_session(self, 3, "admin", "admin", 19),
            issue_session(self, 5, "pending", "owner", None, pending=True),
        ):
            for operation in self.operations(actor):
                with self.subTest(actor=actor), self.assertRaises(AuthorizationError):
                    operation()
        self.connect.assert_not_called()

    def test_current_database_account_state_is_checked_for_every_operation(self):
        for state in (
            None, ("owner", None, False, None, None, False, 0),
            ("owner", None, True, None, None, True, 0),
            ("owner", None, True, None, None, False, 1),
            ("employee", 17, True, "Receptionist", "active", False, 0),
            ("owner", 17, True, "Receptionist", "active", False, 0),
        ):
            for index in range(2):
                actor = issue_session(self, 1, "owner", "owner", None)
                self.cursor.fetchone.return_value = state
                with self.subTest(state=state, operation=index), self.assertRaises(AuthorizationError):
                    self.operations(actor)[index]()
                self.cursor.fetchone.return_value = OWNER
                with self.assertRaises(AuthorizationError):
                    self.operations(actor)[index]()

    def test_owner_service_has_no_registration_operation(self):
        self.assertFalse(hasattr(self.service, "register"))
        with self.assertRaises(AttributeError):
            self.service.register(actor=self.owner, guest=GUEST)
        self.connect.assert_not_called()

    def test_each_required_permission_is_enforced(self):
        for permission, index in (
            (Permission.VIEW_OWNER_DASHBOARD, 0), (Permission.VIEW_OWNER_DASHBOARD, 1),
            (Permission.VIEW_GUEST_INFORMATION, 0),
            (Permission.VIEW_GUEST_INFORMATION, 1), (Permission.VIEW_BOOKINGS, 1),
        ):
            with self.subTest(permission=permission, operation=index), patch.dict(
                ROLE_PERMISSIONS, owner=OWNER_PERMISSIONS - {permission},
            ), self.assertRaises(AuthorizationError):
                self.operations(self.owner)[index]()




    def test_connection_failures_have_safe_read_errors(self):
        self.connect.side_effect = psycopg.OperationalError("private diagnostics")
        for index, key in enumerate(("guest_error_load", "guest_error_load")):
            with self.subTest(operation=index), self.assertRaises(GuestError) as error:
                self.operations(self.owner)[index]()
            self.assertEqual(str(error.exception), key)
            self.assertTrue(error.exception.__suppress_context__)



class OwnerGuestsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.service = Mock()
        self.service.list_guests.return_value = ((GuestSummary(*SUMMARY),), False)

    def page(self):
        page = OwnerGuestsPage(self.owner, self.service)
        self.addCleanup(page.close)
        return page

    def test_owner_navigation_loads_authorized_guests_page_and_forwards_revocation(self):
        shell = OwnerDashboardWidget(self.owner)
        self.addCleanup(shell.close)
        page = shell._pages["guests"]
        self.assertIsInstance(page, OwnerGuestsPage)
        self.assertIsInstance(page.service, OwnerGuestService)
        with patch.object(page.service, "list_guests", return_value=((), False)) as listing:
            shell._nav_buttons["guests"].click()
            listing.assert_called_once_with(actor=self.owner, search="", after_id=None)
            self.assertIs(shell.page_stack.currentWidget(), page)
        revoked = Mock()
        shell.access_revoked.connect(revoked)
        page.access_revoked.emit()
        revoked.assert_called_once()

    def test_loading_search_pagination_and_explicit_refresh(self):
        page = self.page()

        def load(**kwargs):
            self.assertEqual(page.message.text(), tr("owner_section_loading"))
            self.assertFalse(page.table.isEnabled())
            return (GuestSummary(*SUMMARY),), True

        self.service.list_guests.side_effect = load
        page.search.setText("Омарова")
        page.search_directory()
        self.assertEqual(page.table.item(0, 1).text(), "Омарова Алия")
        self.assertTrue(page.table.isEnabled())
        page.next_button.click()
        self.service.list_guests.assert_called_with(actor=self.owner, search="Омарова", after_id=7)
        page.previous_button.click()
        self.service.list_guests.assert_called_with(actor=self.owner, search="Омарова", after_id=None)
        refresh = next(button for button in page.findChildren(QPushButton) if button.text() == tr("refresh"))
        self.service.list_guests.reset_mock()
        refresh.click()
        self.service.list_guests.assert_called_once_with(actor=self.owner, search="Омарова", after_id=None)

    def test_details_and_booking_history_use_existing_dialog(self):
        page = self.page()
        page.reload()
        page.table.selectRow(0)
        self.service.get_details.return_value = DETAILS
        with patch("ui.employee.guests_page.GuestDetailsDialog") as dialog:
            page.open_details()
            dialog.assert_called_once_with(DETAILS, page)
            dialog.return_value.exec.assert_called_once()
        self.service.get_details.assert_called_once_with(actor=self.owner, guest_id=7)



    def test_empty_errors_and_revocation_restore_loading_state(self):
        page = self.page()
        self.service.list_guests.return_value = ((), False)
        page.reload()
        self.assertEqual(page.message.text(), tr("guest_empty"))
        self.assertEqual(page.table.rowCount(), 0)
        self.assertFalse(page.next_button.isEnabled())
        self.service.list_guests.side_effect = GuestError("guest_error_load")
        page.reload()
        self.assertEqual(page.message.text(), tr("guest_error_load"))
        self.assertTrue(page.table.isEnabled())
        revoked = Mock()
        page.access_revoked.connect(revoked)
        self.service.list_guests.side_effect = AuthorizationError()
        page.reload()
        revoked.assert_called_once()
        self.assertTrue(page.table.isEnabled())

    def test_missing_guest_has_safe_message(self):
        page = self.page()
        page.reload()
        page.table.selectRow(0)
        self.service.get_details.return_value = None
        page.open_details()
        self.assertEqual(page.message.text(), tr("guest_not_found"))


    def test_owner_has_no_registration_controls_or_dialog_path(self):
        page = self.page()
        self.assertFalse(any(button.text() == tr("guest_register") for button in page.findChildren(QPushButton)))
        with patch("ui.employee.guests_page.GuestRegistrationDialog") as dialog:
            with self.assertRaises(AuthorizationError):
                page.open_registration()
            dialog.assert_not_called()
        self.service.register.assert_not_called()

    def test_reception_registration_remains_available_and_refreshes(self):
        actor = issue_session(self, 2, "reception", "employee", 17)
        page = GuestsPage(actor, self.service)
        self.addCleanup(page.close)
        self.service.register.return_value = 7
        values = ("Алия", "Омарова", "01.01.1990", "+77001234567", "guest@example.test",
                  "test-document", "Казахстан", "Алматы")

        def submit(dialog):
            for field, value in zip(dialog.fields.values(), values, strict=True):
                field.setText(value)
            dialog.submit()
            self.assertEqual(dialog.fields["document_number"].text(), "")
            return dialog.result()

        with patch.object(GuestRegistrationDialog, "exec", submit):
            button = next(button for button in page.findChildren(QPushButton) if button.text() == tr("guest_register"))
            button.click()
        self.service.register.assert_called_once()
        self.assertEqual(self.service.register.call_args.kwargs["actor"], actor)
        self.assertEqual(self.service.register.call_args.kwargs["guest"].validated_fields(), GUEST.validated_fields())
        self.service.list_guests.assert_called_once_with(actor=actor, search="", after_id=None)
        self.assertEqual(page.message.text(), tr("guest_registered_success", guest_id=7))
