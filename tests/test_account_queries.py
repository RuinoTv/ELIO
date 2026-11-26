"""Unit tests for employee account lookup queries."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from database.queries import (
    employee_account_exists,
    get_account_access_state,
    lock_employee_for_account,
    username_exists,
)


class AccountQueryTests(unittest.TestCase):
    def test_account_state_query_uses_bound_user_id(self) -> None:
        cursor = MagicMock()
        cursor.fetchone.return_value = ("employee", 17, True, "Receptionist", "active", False, 0)

        profile = get_account_access_state(cursor, 42)

        self.assertEqual(
            profile,
            {"user_role": "employee", "employee_id": 17, "is_active": True,
             "dolzhnost": "Receptionist", "status_sotrudnika": "active",
             "must_change_password": False, "session_version": 0},
        )
        sql, params = cursor.execute.call_args.args
        self.assertIn("u.user_id = %s", sql)
        self.assertIn("e.sotrudnik_id = u.employee_id", sql)
        self.assertNotIn("password_hash", sql)
        self.assertNotIn("FOR SHARE", sql)
        self.assertEqual(params, (42,))

    def test_provisioning_can_lock_the_actor_account(self) -> None:
        cursor = MagicMock()
        cursor.fetchone.return_value = ("owner", None, True, None, None, False, 0)
        get_account_access_state(cursor, 42, lock_account=True)
        self.assertIn("FOR SHARE OF u", cursor.execute.call_args.args[0])

    def test_account_eligibility_query_locks_employee_row(self) -> None:
        cursor = MagicMock()
        cursor.fetchone.return_value = ("Receptionist", "active")

        profile = lock_employee_for_account(cursor, 17)

        sql, params = cursor.execute.call_args.args
        self.assertIn("FOR UPDATE", sql)
        self.assertEqual(params, (17,))
        self.assertEqual(profile["dolzhnost"], "Receptionist")

    def test_employee_account_existence_is_bound_to_employee_id(self) -> None:
        cursor = MagicMock()
        cursor.fetchone.return_value = (True,)

        self.assertTrue(employee_account_exists(cursor, 17))
        sql, params = cursor.execute.call_args.args
        self.assertIn("employee_id = %s", sql)
        self.assertEqual(params, (17,))

    def test_username_existence_query_is_case_insensitive_and_parameterized(self) -> None:
        cursor = MagicMock()
        cursor.fetchone.return_value = (True,)

        self.assertTrue(username_exists(cursor, "Reception.User"))
        sql, params = cursor.execute.call_args.args
        self.assertIn("lower(username) = lower(%s)", sql)
        self.assertEqual(params, ("Reception.User",))


if __name__ == "__main__":
    unittest.main()
