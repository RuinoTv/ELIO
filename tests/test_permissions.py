"""Unit tests for centralized Owner and Reception authorization rules."""

from __future__ import annotations

import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

from services.auth_service import AuthenticatedUser, AuthService
from tests.session_fixtures import issue_session
from services.permissions import (
    AuthorizationError,
    OWNER_PERMISSIONS,
    Permission,
    RECEPTION_PERMISSIONS,
    has_permission,
    require_permission,
    require_permissions,
)


class PermissionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.receptionist = issue_session(self, 2, "desk-user", "employee", 17)
        self.admin = issue_session(self, 3, "admin-user", "admin", 21)
        self.cursor = MagicMock()

    def test_active_receptionist_is_allowed_reception_permissions(self) -> None:
        expected = {
            Permission.VIEW_ROOMS,
            Permission.COMPLETE_CLEANING,
            Permission.VIEW_BOOKINGS, Permission.CREATE_BOOKINGS, Permission.EDIT_BOOKINGS,
            Permission.CANCEL_BOOKINGS, Permission.CHECK_IN, Permission.CHECK_OUT,
            Permission.VIEW_GUEST_INFORMATION, Permission.REGISTER_GUESTS,
            Permission.VIEW_PAYMENTS, Permission.ACCEPT_PAYMENTS, Permission.RECORD_PAYMENTS,
        }
        self.assertEqual(RECEPTION_PERMISSIONS, expected)
        self.cursor.fetchone.return_value = ("employee", 17, True, "Receptionist", "active", False, 0)
        for permission in expected:
            with self.subTest(permission=permission):
                require_permission(self.receptionist, permission, cursor=self.cursor)
        self.assertEqual(self.cursor.execute.call_count, len(expected))

    def test_reception_is_denied_refunds_deletes_salary_and_account_management(self) -> None:
        restricted = (
            Permission.REFUND_PAYMENTS,
            Permission.DELETE_RECORDS,
            Permission.VIEW_EMPLOYEE_SALARIES,
            Permission.MANAGE_EMPLOYEE_ACCOUNTS,
            Permission.ACCESS_OWNER_SETTINGS,
            Permission.VIEW_OWNER_DASHBOARD,
        )
        for permission in restricted:
            with self.subTest(permission=permission):
                with self.assertRaises(AuthorizationError):
                    require_permission(self.receptionist, permission, cursor=self.cursor)
        self.cursor.execute.assert_not_called()

    def test_employee_status_and_position_are_rechecked_from_database(self) -> None:
        for position, status in (
            ("Administrator", "active"), ("Receptionist", "probation"),
            ("Receptionist", "on_leave"), ("Receptionist", "dismissed"), (None, None),
        ):
            with self.subTest(position=position, status=status):
                user = issue_session(self, 2, "desk-user", "employee", 17)
                self.cursor.fetchone.return_value = ("employee", 17, True, position, status, False, 0)
                with self.assertRaises(AuthorizationError):
                    require_permission(user, Permission.VIEW_BOOKINGS, cursor=self.cursor)
        self.assertEqual(self.cursor.execute.call_count, 5)

    def test_owner_retains_owner_permissions_with_current_account(self) -> None:
        self.assertEqual(OWNER_PERMISSIONS, frozenset(Permission))
        self.cursor.fetchone.return_value = ("owner", None, True, None, None, False, 0)
        for permission in OWNER_PERMISSIONS:
            require_permission(self.owner, permission, cursor=self.cursor)
        self.assertEqual(self.cursor.execute.call_count, len(OWNER_PERMISSIONS))

    def test_owner_identity_must_not_reference_an_employee(self) -> None:
        invalid_owner = issue_session(self, 1, "owner", "owner", 17)
        self.cursor.fetchone.return_value = ("owner", 17, True, None, None, False, 0)
        with self.assertRaises(AuthorizationError):
            require_permission(invalid_owner, Permission.VIEW_OWNER_DASHBOARD, cursor=self.cursor)

    def test_constructed_actors_and_session_copies_are_rejected(self) -> None:
        for actor, permission in (
            (SimpleNamespace(user_role="owner", employee_id=None), Permission.MANAGE_EMPLOYEE_ACCOUNTS),
            (AuthenticatedUser(1, "owner", "owner", None), Permission.VIEW_OWNER_DASHBOARD),
            (replace(self.receptionist), Permission.VIEW_BOOKINGS),
        ):
            with self.subTest(actor=actor), self.assertRaises(AuthorizationError):
                require_permission(actor, permission, cursor=self.cursor)
        self.cursor.execute.assert_not_called()

    def test_logout_invalidates_a_previously_valid_session(self) -> None:
        self.cursor.fetchone.return_value = ("owner", None, True, None, None, False, 0)
        require_permission(self.owner, Permission.VIEW_OWNER_DASHBOARD, cursor=self.cursor)
        AuthService.logout(self.owner)
        with self.assertRaises(AuthorizationError):
            require_permission(self.owner, Permission.VIEW_OWNER_DASHBOARD, cursor=self.cursor)
        self.cursor.execute.assert_called_once()

    def test_account_changes_revoke_session_even_if_state_is_restored(self) -> None:
        active = ("employee", 17, True, "Receptionist", "active", False, 0)
        for state in (None, ("employee", 17, False, "Receptionist", "active", False, 0),
                      ("admin", 17, True, "Receptionist", "active", False, 0),
                      ("employee", 18, True, "Receptionist", "active", False, 0)):
            with self.subTest(state=state):
                user = issue_session(self, 2, "desk-user", "employee", 17)
                self.cursor.fetchone.return_value = active
                require_permission(user, Permission.VIEW_BOOKINGS, cursor=self.cursor)
                self.cursor.fetchone.return_value = state
                with self.assertRaises(AuthorizationError):
                    require_permission(user, Permission.VIEW_BOOKINGS, cursor=self.cursor)
                self.cursor.fetchone.return_value = active
                with self.assertRaises(AuthorizationError):
                    require_permission(user, Permission.VIEW_BOOKINGS, cursor=self.cursor)

    def test_admin_is_denied_until_admin_permissions_are_defined(self) -> None:
        with self.assertRaises(AuthorizationError):
            require_permission(self.admin, Permission.VIEW_BOOKINGS, cursor=self.cursor)

    def test_has_permission_exposes_role_level_grants_for_navigation(self) -> None:
        self.assertTrue(has_permission(self.receptionist, Permission.CHECK_IN))
        self.assertFalse(has_permission(self.receptionist, Permission.REFUND_PAYMENTS))
        self.assertTrue(has_permission(self.owner, Permission.MANAGE_EMPLOYEE_ACCOUNTS))
        self.assertFalse(has_permission(self.admin, Permission.VIEW_BOOKINGS))

    def test_multiple_reception_permissions_share_one_employee_status_lookup(self) -> None:
        self.cursor.fetchone.return_value = ("employee", 17, True, "Receptionist", "active", False, 0)
        require_permissions(
            self.receptionist,
            (Permission.VIEW_BOOKINGS, Permission.VIEW_GUEST_INFORMATION, Permission.VIEW_PAYMENTS),
            cursor=self.cursor,
        )
        self.cursor.execute.assert_called_once()
        self.assertEqual(self.cursor.execute.call_args.args[1], (self.receptionist.user_id,))


if __name__ == "__main__":
    unittest.main()
