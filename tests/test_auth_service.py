"""Safe authentication tests; all database operations are mocked."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

import psycopg

from services.auth_service import (
    AccountProvisioningError,
    AuthService,
    AuthenticatedUser,
    InactiveAccountError,
    InvalidCredentialsError,
)
from services.permissions import AuthorizationError
from tests.session_fixtures import issue_session


class AuthServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cursor = MagicMock()
        self.cursor.__enter__.return_value = self.cursor
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.connection.cursor.return_value = self.cursor
        self.connection_factory = MagicMock(return_value=self.connection)
        self.service = AuthService(connection_factory=self.connection_factory)
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.receptionist = issue_session(self, 2, "desk-user", "employee", 17)
        self.cursor.fetchone.return_value = ("owner", None, True, None, None, False, 0)
        self.active_reception_profile = {
            "dolzhnost": "Receptionist",
            "status_sotrudnika": "active",
        }

    def test_three_character_password_is_rejected_for_employee_account_roles(self) -> None:
        for role in ("admin", "employee"):
            with self.subTest(role=role):
                with self.assertRaisesRegex(AccountProvisioningError, "at least 4 characters"):
                    self.service.create_account(
                        actor=self.owner,
                        username="valid-user",
                        password="abc",
                        user_role=role,
                        employee_id=17,
                    )
        self.connection_factory.assert_not_called()

    def test_four_and_longer_passwords_are_accepted_for_employee_account_roles(self) -> None:
        with patch(
            "services.auth_service.lock_employee_for_account",
            return_value=self.active_reception_profile,
        ), patch("services.auth_service.employee_account_exists", return_value=False), patch(
            "services.auth_service.username_exists", return_value=False
        ), patch(
            "services.auth_service.insert_user", return_value=51
        ) as insert_user, patch.object(AuthService, "hash_password", return_value="test-hash"):
            for role in ("employee",):
                for password in ("abcd", "abcde"):
                    with self.subTest(role=role, password_length=len(password)):
                        user_id = self.service.create_account(
                            actor=self.owner,
                            username="valid-user",
                            password=password,
                            user_role=role,
                            employee_id=17,
                        )
                        self.assertEqual(user_id, 51)
            self.assertEqual(insert_user.call_count, 2)

    def test_owner_cannot_provision_admin_account(self) -> None:
        with self.assertRaisesRegex(AccountProvisioningError, "Unsupported user role"):
            self.service.create_account(
                actor=self.owner, username="valid-user", password="abcd",
                user_role="admin", employee_id=17,
            )
        self.connection_factory.assert_not_called()

    def test_revoked_owner_cannot_reach_provisioning_queries(self) -> None:
        self.cursor.fetchone.return_value = ("owner", None, False, None, None, False, 0)
        with patch("services.auth_service.lock_employee_for_account") as lock_employee:
            with self.assertRaises(AuthorizationError):
                self.service.create_account(
                    actor=self.owner, username="valid-user", password="abcd",
                    user_role="employee", employee_id=17,
                )
        lock_employee.assert_not_called()

    def test_insert_uniqueness_error_is_wrapped_and_exits_transaction(self) -> None:
        with (
            patch("services.auth_service.lock_employee_for_account",
                  return_value=self.active_reception_profile),
            patch("services.auth_service.employee_account_exists", return_value=False),
            patch("services.auth_service.username_exists", return_value=False),
            patch("services.auth_service.insert_user",
                  side_effect=psycopg.errors.UniqueViolation("private diagnostic")),
            patch.object(AuthService, "hash_password", return_value="test-hash"),
        ):
            with self.assertRaisesRegex(AccountProvisioningError, "already has an account") as error:
                self.service.create_account(
                    actor=self.owner, username="valid-user", password="abcd",
                    user_role="employee", employee_id=17,
                )
        self.assertNotIn("private diagnostic", str(error.exception))
        self.assertIs(self.connection.__exit__.call_args.args[0], psycopg.errors.UniqueViolation)

    def test_only_active_receptionists_receive_employee_accounts(self) -> None:
        rejected_profiles = (
            {"dolzhnost": "Administrator", "status_sotrudnika": "active"},
            {"dolzhnost": "Receptionist", "status_sotrudnika": "probation"},
            {"dolzhnost": "Receptionist", "status_sotrudnika": "on_leave"},
            {"dolzhnost": "Receptionist", "status_sotrudnika": "dismissed"},
        )
        with patch("services.auth_service.employee_account_exists", return_value=False), patch(
            "services.auth_service.username_exists", return_value=False
        ), patch("services.auth_service.insert_user") as insert_user:
            for profile in rejected_profiles:
                with self.subTest(profile=profile), patch(
                    "services.auth_service.lock_employee_for_account", return_value=profile
                ):
                    with self.assertRaisesRegex(AccountProvisioningError, "active Receptionists"):
                        self.service.create_account(
                            actor=self.owner,
                            username="valid-user",
                            password="abcd",
                            user_role="employee",
                            employee_id=17,
                        )
        insert_user.assert_not_called()

    def test_employee_with_existing_account_is_rejected(self) -> None:
        with patch(
            "services.auth_service.lock_employee_for_account",
            return_value=self.active_reception_profile,
        ), patch("services.auth_service.employee_account_exists", return_value=True), patch(
            "services.auth_service.username_exists", return_value=False
        ), patch("services.auth_service.insert_user") as insert_user:
            with self.assertRaisesRegex(AccountProvisioningError, "already has an account"):
                self.service.create_account(
                    actor=self.owner,
                    username="valid-user",
                    password="abcd",
                    user_role="employee",
                    employee_id=17,
                )
        insert_user.assert_not_called()

    def test_case_insensitive_existing_username_is_rejected(self) -> None:
        with patch(
            "services.auth_service.lock_employee_for_account",
            return_value=self.active_reception_profile,
        ), patch("services.auth_service.employee_account_exists", return_value=False), patch(
            "services.auth_service.username_exists", return_value=True
        ) as username_query, patch("services.auth_service.insert_user") as insert_user:
            with self.assertRaisesRegex(AccountProvisioningError, "Username already exists"):
                self.service.create_account(
                    actor=self.owner,
                    username="Reception.User",
                    password="abcd",
                    user_role="employee",
                    employee_id=17,
                )
        username_query.assert_called_once_with(self.cursor, "Reception.User")
        insert_user.assert_not_called()

    def test_employee_cannot_provision_an_account(self) -> None:
        with self.assertRaises(AuthorizationError):
            self.service.create_account(
                actor=self.receptionist,
                username="another-user",
                password="abcd",
                user_role="employee",
                employee_id=17,
            )
        self.connection_factory.assert_not_called()

    def test_constructed_owner_cannot_provision_an_account(self) -> None:
        with self.assertRaises(AuthorizationError):
            self.service.create_account(
                actor=AuthenticatedUser(1, "owner", "owner", None),
                username="valid-user", password="abcd", user_role="employee", employee_id=17,
            )
        self.connection_factory.assert_not_called()

    def test_owner_accounts_remain_separate_from_employee_provisioning(self) -> None:
        with self.assertRaisesRegex(AccountProvisioningError, "Unsupported user role"):
            self.service.create_account(
                actor=self.owner,
                username="another-owner",
                password="abcd",
                user_role="owner",
            )
        self.connection_factory.assert_not_called()

    def test_hash_uses_unique_salts_and_verifies_password(self) -> None:
        first = self.service.hash_password("correct horse battery staple")
        second = self.service.hash_password("correct horse battery staple")
        self.assertNotEqual(first, second)
        self.assertTrue(self.service.verify_password("correct horse battery staple", first))
        self.assertFalse(self.service.verify_password("incorrect password", first))

    def test_malformed_hash_is_rejected(self) -> None:
        self.assertFalse(self.service.verify_password("anything", "not-a-valid-hash"))

    @patch("services.auth_service.find_user_by_username", return_value=None)
    def test_unknown_username_is_rejected(self, find_user: MagicMock) -> None:
        with self.assertRaises(InvalidCredentialsError):
            self.service.authenticate("nobody", "secret")
        find_user.assert_called_once_with(self.cursor, "nobody")

    @patch("services.auth_service.update_last_login")
    @patch("services.auth_service.find_user_by_username")
    def test_inactive_account_is_rejected(self, find_user: MagicMock, update: MagicMock) -> None:
        find_user.return_value = {
            "user_id": 7,
            "username": "guest",
            "password_hash": self.service.hash_password("a secure password"),
            "user_role": "employee",
            "employee_id": 12,
            "is_active": False,
            "must_change_password": False,
            "session_version": 0,
        }
        with self.assertRaises(InactiveAccountError):
            self.service.authenticate("GUEST", "a secure password")
        update.assert_not_called()

    @patch("services.auth_service.update_last_login")
    @patch("services.auth_service.find_user_by_username")
    def test_success_returns_user_and_updates_last_login(
        self, find_user: MagicMock, update: MagicMock
    ) -> None:
        find_user.return_value = {
            "user_id": 9,
            "username": "owner-one",
            "password_hash": self.service.hash_password("a secure password"),
            "user_role": "owner",
            "employee_id": None,
            "is_active": True,
            "must_change_password": False,
            "session_version": 0,
        }
        user = self.service.authenticate(" Owner-One ", "a secure password")
        self.addCleanup(self.service.logout, user)
        self.assertEqual(user, AuthenticatedUser(9, "owner-one", "owner", None))
        update.assert_called_once_with(self.cursor, 9)


if __name__ == "__main__":
    unittest.main()
