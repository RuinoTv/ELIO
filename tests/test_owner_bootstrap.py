"""Mock-only tests for one-time Owner bootstrap behavior."""

from __future__ import annotations

import unittest
from unittest.mock import Mock, call, patch

import psycopg

from services.owner_bootstrap import (
    OwnerAlreadyExistsError,
    OwnerBootstrapDatabaseError,
    OwnerBootstrapValidationError,
    bootstrap_owner,
)


class FakeCursor:
    def __init__(self) -> None:
        self.statements: list[tuple[str, tuple[object, ...] | None]] = []
        self.result: tuple[int] | None = (41,)

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        return False

    def execute(self, sql: str, params: tuple[object, ...] | None = None) -> None:
        self.statements.append((sql, params))

    def fetchone(self) -> tuple[int] | None:
        return self.result


class FakeConnection:
    def __init__(self) -> None:
        self.cursor_instance = FakeCursor()
        self.committed = False
        self.rolled_back = False

    def __enter__(self) -> "FakeConnection":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        self.rolled_back = exc_type is not None
        self.committed = exc_type is None
        return False

    def cursor(self) -> FakeCursor:
        return self.cursor_instance


class OwnerBootstrapTests(unittest.TestCase):
    def setUp(self) -> None:
        self.connection = FakeConnection()
        self.connection_factory = Mock(return_value=self.connection)
        self.password_hasher = Mock(return_value="test-hash-value")
        lock_patch = patch("services.owner_bootstrap.lock_owner_bootstrap")
        exists_patch = patch("services.owner_bootstrap.owner_exists", return_value=False)
        self.lock = lock_patch.start()
        self.addCleanup(lock_patch.stop)
        self.owner_exists = exists_patch.start()
        self.addCleanup(exists_patch.stop)

    def test_bootstrap_locks_before_checking_and_inserting(self) -> None:
        operations = Mock()
        operations.attach_mock(self.lock, "lock")
        operations.attach_mock(self.owner_exists, "exists")
        with patch("services.owner_bootstrap.create_owner", return_value=41) as insert:
            operations.attach_mock(insert, "insert")
            self._bootstrap()
        cursor = self.connection.cursor_instance
        self.assertEqual(operations.mock_calls, [
            call.lock(cursor),
            call.exists(cursor),
            call.insert(cursor, username="elio-owner", password_hash="test-hash-value"),
        ])

    def test_successful_owner_creation(self) -> None:
        user_id = bootstrap_owner(
            username="  elio-owner  ",
            password="correct horse battery",
            password_confirmation="correct horse battery",
            connection_factory=self.connection_factory,
            password_hasher=self.password_hasher,
        )

        self.assertEqual(user_id, 41)
        self.assertTrue(self.connection.committed)
        self.assertFalse(self.connection.rolled_back)
        self.password_hasher.assert_called_once_with("correct horse battery")
        self.lock.assert_called_once()
        self.owner_exists.assert_called_once()
        insert_sql, insert_params = self.connection.cursor_instance.statements[-1]
        self.assertIn("INSERT INTO elio_users", insert_sql)
        self.assertIn("employee_id, username, password_hash, user_role, is_active", insert_sql)
        self.assertIn("VALUES (NULL, %s, %s, 'owner', TRUE)", insert_sql)
        self.assertEqual(insert_params, ("elio-owner", "test-hash-value"))

    def test_refuses_when_owner_exists(self) -> None:
        self.owner_exists.return_value = True
        with patch("services.owner_bootstrap.create_owner") as insert_owner:
            with self.assertRaises(OwnerAlreadyExistsError):
                self._bootstrap()
        insert_owner.assert_not_called()
        self.assertTrue(self.connection.rolled_back)

    def test_empty_username_is_rejected(self) -> None:
        with self.assertRaises(OwnerBootstrapValidationError):
            self._bootstrap(username="   ")
        self.connection_factory.assert_not_called()

    def test_three_character_password_is_rejected(self) -> None:
        with self.assertRaises(OwnerBootstrapValidationError):
            self._bootstrap(password="abc", password_confirmation="abc")
        self.connection_factory.assert_not_called()

    def test_four_character_password_is_accepted(self) -> None:
        user_id = self._bootstrap(password="abcd", password_confirmation="abcd")
        self.assertEqual(user_id, 41)
        self.assertTrue(self.connection.committed)

    def test_password_longer_than_four_characters_is_accepted(self) -> None:
        user_id = self._bootstrap(password="abcde", password_confirmation="abcde")
        self.assertEqual(user_id, 41)
        self.assertTrue(self.connection.committed)

    def test_password_confirmation_mismatch_is_rejected(self) -> None:
        with self.assertRaises(OwnerBootstrapValidationError):
            self._bootstrap(password_confirmation="different password")
        self.connection_factory.assert_not_called()

    def test_database_error_rolls_back(self) -> None:
        self.lock.side_effect = psycopg.OperationalError("database unavailable")
        with self.assertRaises(OwnerBootstrapDatabaseError):
            self._bootstrap()
        self.assertTrue(self.connection.rolled_back)
        self.assertFalse(self.connection.committed)

    def _bootstrap(self, **overrides: str) -> int:
        args = {
            "username": "elio-owner",
            "password": "correct horse battery",
            "password_confirmation": "correct horse battery",
            "connection_factory": self.connection_factory,
            "password_hasher": self.password_hasher,
        }
        args.update(overrides)
        return bootstrap_owner(**args)


if __name__ == "__main__":
    unittest.main()
