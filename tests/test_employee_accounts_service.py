import unittest
from unittest.mock import MagicMock, patch

import psycopg

from services.auth_service import AuthService, InvalidCredentialsError
from services.employee_accounts_service import EmployeeAccountError, EmployeeAccountsService
from services.permissions import AuthorizationError, Permission, require_permission
from services.sessions import is_current_session
from tests.session_fixtures import issue_session


class EmployeeAccountLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.employee = issue_session(self, 2, "front-desk", "employee", 17)
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = ("owner", None, True, None, None, False, 0)
        self.connect = MagicMock(return_value=self.connection)
        self.service = EmployeeAccountsService(self.connect)

    def test_create_generates_secret_and_only_sends_hash_to_insert(self):
        self.cursor.fetchone.side_effect = [
            ("owner", None, True, None, None, False, 0), ("Receptionist", "active"),
            (False,), (False,), (2,),
        ]
        credential = self.service.create(actor=self.owner, employee_id=17, username="front-desk")
        self.assertGreaterEqual(len(credential.password), 32)
        self.assertNotIn(credential.password, repr(credential))
        sql, values = self.cursor.execute.call_args.args
        self.assertIn("must_change_password", sql)
        self.assertIn("TRUE", sql)
        self.assertNotIn(credential.password, values)
        self.assertTrue(AuthService.verify_password(credential.password, values[2]))

    def test_disable_and_reactivate_are_employee_scoped_and_revoke_old_version(self):
        self.cursor.rowcount = 1
        self.service.set_active(actor=self.owner, employee_id=17, active=False)
        sql, values = self.cursor.execute.call_args.args
        self.assertIn("user_role = 'employee'", sql)
        self.assertIn("session_version = session_version + 1", sql)
        self.assertEqual(values, (False, 17, False))
        self.cursor.fetchone.side_effect = [
            ("owner", None, True, None, None, False, 0), ("Receptionist", "active"),
            ("employee", 17, True, "Receptionist", "active", False, 2),
        ]
        self.service.set_active(actor=self.owner, employee_id=17, active=True)
        with self.assertRaises(AuthorizationError):
            require_permission(self.employee, Permission.VIEW_ROOMS, cursor=self.cursor)
        self.assertFalse(is_current_session(self.employee))

    def test_reset_stores_hash_and_sets_pending(self):
        self.cursor.rowcount = 1
        self.cursor.fetchone.side_effect = [
            ("owner", None, True, None, None, False, 0), ("Receptionist", "active"),
        ]
        credential = self.service.reset_password(actor=self.owner, employee_id=17)
        sql, values = self.cursor.execute.call_args.args
        self.assertIn("must_change_password = TRUE", sql)
        self.assertIn("session_version = session_version + 1", sql)
        self.assertNotIn(credential.password, values)
        self.assertTrue(AuthService.verify_password(credential.password, values[0]))

    def test_non_owner_and_inactive_owner_cannot_modify_accounts(self):
        self.cursor.fetchone.return_value = ("owner", None, False, None, None, False, 0)
        for actor in (self.employee, self.owner):
            self.cursor.reset_mock()
            with self.assertRaises(AuthorizationError):
                self.service.set_active(actor=actor, employee_id=17, active=False)
        self.assertFalse(any(call.args[0].lstrip().startswith("UPDATE")
                             for call in self.cursor.execute.call_args_list))

    def test_db_error_does_not_expose_diagnostics(self):
        self.connect.side_effect = psycopg.OperationalError("private diagnostic")
        with self.assertRaisesRegex(EmployeeAccountError, "^employee_account_db_error$"):
            self.service.list_accounts(actor=self.owner)

    def test_pending_login_cannot_access_reception_until_password_change(self):
        auth = AuthService(self.connect)
        hashed = auth.hash_password("temporary")
        self.cursor.fetchone.side_effect = [
            (2, "front-desk", hashed, "employee", 17, True, True, 0),
            ("Receptionist", "active"), (hashed,), (1,),
            ("employee", 17, True, "Receptionist", "active", False, 1),
        ]
        pending = auth.authenticate("front-desk", "temporary")
        self.addCleanup(auth.logout, pending)
        with self.assertRaises(AuthorizationError):
            require_permission(pending, Permission.VIEW_ROOMS, cursor=self.cursor)
        user = auth.change_temporary_password(
            actor=pending, temporary_password="temporary", new_password="personal-password"
        )
        self.addCleanup(auth.logout, user)
        self.assertFalse(is_current_session(pending))
        self.assertFalse(user.must_change_password)
        self.assertEqual(user.session_version, 1)
        sql, values = self.cursor.execute.call_args.args
        self.assertIn("must_change_password = FALSE", sql)
        self.assertTrue(auth.verify_password("personal-password", values[0]))
        require_permission(user, Permission.VIEW_ROOMS, cursor=self.cursor)

    def test_wrong_temporary_password_does_not_write(self):
        pending = issue_session(self, 2, "front-desk", "employee", 17, pending=True)
        self.cursor.fetchone.side_effect = [("Receptionist", "active"), ("stored hash",)]
        auth = AuthService(self.connect)
        with patch.object(auth, "verify_password", return_value=False):
            with self.assertRaises(InvalidCredentialsError):
                auth.change_temporary_password(
                    actor=pending, temporary_password="wrong", new_password="personal-password"
                )
        self.assertFalse(any(call.args[0].lstrip().startswith("UPDATE")
                             for call in self.cursor.execute.call_args_list))
