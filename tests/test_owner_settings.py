"""Owner settings authorization and information-only UI checks."""

from dataclasses import asdict, replace
import os
import unittest
from unittest.mock import MagicMock, Mock, patch

import psycopg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QAbstractButton, QComboBox, QLineEdit

from localization import tr
from services.auth_service import AuthService
from services.owner_settings_service import OwnerSettingsInfo, OwnerSettingsService, SettingsUnavailableError
from services.permissions import AuthorizationError, OWNER_PERMISSIONS, Permission, ROLE_PERMISSIONS
from services.sessions import AuthenticatedUser
from tests.session_fixtures import issue_session
from ui.owner.owner_dashboard import OwnerDashboardWidget
from ui.owner.settings_page import OwnerSettingsPage


OWNER = ("owner", None, True, None, None, False, 0)


class OwnerSettingsServiceTests(unittest.TestCase):
    def setUp(self):
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = OWNER
        self.connect = Mock(return_value=self.connection)
        self.service = OwnerSettingsService(self.connect)

    def test_valid_owner_checks_current_account_in_read_only_transaction(self):
        self.assertEqual(self.service.load(actor=self.owner), OwnerSettingsInfo("owner"))
        self.assertEqual(self.cursor.execute.call_args_list[0].args, ("SET TRANSACTION READ ONLY",))
        self.assertEqual(self.cursor.execute.call_args_list[1].args[1], (1,))
        self.connection.__exit__.assert_called_once_with(None, None, None)

    def test_invalid_copied_pending_non_owner_and_expired_sessions(self):
        expired = issue_session(self, 5, "old", "owner", None)
        AuthService.logout(expired)
        for actor in (None, object(), AuthenticatedUser(1, "owner", "owner", None), replace(self.owner), expired,
                      issue_session(self, 2, "reception", "employee", 17),
                      issue_session(self, 3, "admin", "admin", 19),
                      issue_session(self, 4, "pending", "owner", None, pending=True)):
            with self.subTest(actor=actor), self.assertRaises(AuthorizationError):
                self.service.load(actor=actor)
        self.connect.assert_not_called()

    def test_account_state_revalidation_and_permanent_revocation(self):
        for state in (None, ("owner", None, False, None, None, False, 0),
                      ("owner", None, True, None, None, False, 1),
                      ("owner", None, True, None, None, True, 0),
                      ("employee", 17, True, "Receptionist", "active", False, 0),
                      ("owner", 17, True, None, None, False, 0)):
            actor = issue_session(self, 1, "owner", "owner", None)
            self.cursor.fetchone.return_value = state
            with self.subTest(state=state), self.assertRaises(AuthorizationError):
                self.service.load(actor=actor)
            self.cursor.fetchone.return_value = OWNER
            with self.assertRaises(AuthorizationError):
                self.service.load(actor=actor)

    def test_settings_permission_is_required(self):
        with patch.dict(ROLE_PERMISSIONS, owner=OWNER_PERMISSIONS - {Permission.ACCESS_OWNER_SETTINGS}):
            with self.assertRaises(AuthorizationError):
                self.service.load(actor=self.owner)
        self.connect.assert_not_called()

    def test_database_errors_hide_diagnostics(self):
        self.connect.side_effect = psycopg.OperationalError("secret connection diagnostics")
        with self.assertRaises(SettingsUnavailableError) as error:
            self.service.load(actor=self.owner)
        self.assertEqual(str(error.exception), "settings_unavailable")
        self.assertTrue(error.exception.__suppress_context__)

    def test_dto_is_an_explicit_allowlist_without_sensitive_configuration(self):
        with patch.dict(os.environ, {"DB_PASSWORD": "secret-password", "DB_HOST": "secret-host"}):
            info = self.service.load(actor=self.owner)
        self.assertEqual(set(asdict(info)), {"username", "role_key", "language_key", "theme", "application_name", "description_key"})
        self.assertNotIn("secret", repr(info))


class OwnerSettingsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.owner = issue_session(self, 1, "<Owner>", "owner", None)
        self.service = Mock()
        self.service.load.return_value = OwnerSettingsInfo(self.owner.username)
        self.page = OwnerSettingsPage(self.owner, self.service)
        self.addCleanup(self.page.close)

    def test_correct_information_plain_text_and_no_settings_controls(self):
        self.page.reload()
        self.assertEqual([label.text() for label in self.page.values.values()],
                         ["<Owner>", "Владелец", "Русский", "Emerald Luxury", "ELIO", tr("settings_description")])
        for label in self.page.values.values():
            self.assertEqual(label.textFormat(), Qt.TextFormat.PlainText)
        for widget_type in (QAbstractButton, QComboBox, QLineEdit):
            self.assertEqual(self.page.findChildren(widget_type), [])
        self.assertTrue(self.page.message.isHidden())

    def test_revocation_clears_previously_displayed_information(self):
        self.page.reload()
        revoked = Mock()
        self.page.access_revoked.connect(revoked)
        self.service.load.side_effect = AuthorizationError()
        self.page.reload()
        revoked.assert_called_once()
        self.assertTrue(self.page.content.isHidden())
        self.assertTrue(all(label.text() == "" for label in self.page.values.values()))

    def test_authorization_database_failure_is_safe_and_recoverable(self):
        self.service.load.side_effect = SettingsUnavailableError()
        self.page.reload()
        self.assertEqual(self.page.message.text(), tr("settings_unavailable"))
        self.assertTrue(self.page.content.isHidden())
        self.service.load.side_effect = None
        self.page.reload()
        self.assertFalse(self.page.content.isHidden())
        self.assertTrue(self.page.message.isHidden())

    def test_owner_navigation_revalidates_on_every_entry_and_forwards_revocation(self):
        shell = OwnerDashboardWidget(self.owner)
        self.addCleanup(shell.close)
        page = shell._pages["settings"]
        self.assertIsInstance(page.service, OwnerSettingsService)
        page.service = self.service
        shell._show_section("settings")
        shell._show_section("settings")
        self.assertEqual(self.service.load.call_count, 2)
        self.assertIs(shell.page_stack.currentWidget(), page)
        revoked = Mock()
        shell.access_revoked.connect(revoked)
        page.access_revoked.emit()
        revoked.assert_called_once()
