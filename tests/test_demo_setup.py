"""Publication setup guards and public demo hash compatibility; no live DB needed."""
from pathlib import Path
import os
import re
import unittest
from unittest.mock import MagicMock, Mock

from scripts.setup_demo import install, ROOT, SQL_FILES
from services.auth_service import AuthService


class DemoSetupTests(unittest.TestCase):
    def test_forbidden_targets_are_rejected_before_connecting(self):
        connect = Mock()
        for target in ("RRRT", "RRRT_reservation_service_test", "unknown", ""):
            with self.subTest(target=target), self.assertRaises(ValueError):
                install(target, connect)
        connect.assert_not_called()

    def connection(self, actual="elio_github_setup_test", occupied=False):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.execute.return_value.fetchone.side_effect = [(actual,), (occupied,)]
        return connection

    def test_wrong_actual_target_aborts_before_setup_sql(self):
        connection = self.connection(actual="unexpected")
        with self.assertRaises(ValueError):
            install("elio_github_setup_test", Mock(return_value=connection))
        self.assertEqual(connection.execute.call_count, 1)

    def test_nonempty_database_is_never_overwritten(self):
        connection = self.connection(occupied=True)
        with self.assertRaisesRegex(ValueError, "не пуста"):
            install("elio_github_setup_test", Mock(return_value=connection))
        self.assertEqual(connection.execute.call_count, 3)

    def test_install_order_environment_restore_and_transaction_commit(self):
        connection = self.connection()
        previous = os.environ.get("DB_NAME")
        def connect():
            self.assertEqual(os.environ["DB_NAME"], "elio_github_setup_test")
            return connection
        install("elio_github_setup_test", connect)
        self.assertEqual(os.environ.get("DB_NAME"), previous)
        self.assertEqual(connection.execute.call_count, 3 + len(SQL_FILES))
        connection.__exit__.assert_called_once_with(None, None, None)
        for file in SQL_FILES:
            self.assertTrue((ROOT / file).is_file())

    def test_setup_failure_rolls_back_and_restores_environment(self):
        connection = self.connection()
        real = connection.execute
        previous = os.environ.get("DB_NAME")
        counter = 0
        def execute(*args):
            nonlocal counter
            counter += 1
            if counter == 5:
                raise RuntimeError("synthetic failed setup")
            return real.return_value
        connection.execute.side_effect = execute
        with self.assertRaises(RuntimeError):
            install("elio_github_setup_test", Mock(return_value=connection))
        self.assertIs(connection.__exit__.call_args.args[0], RuntimeError)
        self.assertEqual(os.environ.get("DB_NAME"), previous)

    def test_only_approved_demo_hashes_match_existing_authentication(self):
        text = (ROOT / "database/setup/005_demo_accounts.sql").read_text(encoding="utf-8")
        hashes = re.findall(r"'(pbkdf2_sha256\$[^']+)'", text)
        self.assertEqual(len(hashes), 2)
        self.assertIn("'TR'", text)
        self.assertIn("'Timur'", text)
        self.assertNotIn("r1234", text)
        self.assertNotEqual(hashes[0], hashes[1])
        for encoded in hashes:
            self.assertTrue(AuthService.verify_password("r1234", encoded))
            self.assertFalse(AuthService.verify_password("incorrect", encoded))
