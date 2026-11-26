"""Integration setup must fail before connecting to an unapproved database."""

import os
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import MagicMock, patch

import psycopg
from database import connection as database_connection

from tests import test_reservation_postgres as integration


class IntegrationTargetSafetyTests(unittest.TestCase):
    def test_connection_checker_does_not_print_private_diagnostics(self):
        output = StringIO()
        with patch.object(database_connection, "get_connection", side_effect=psycopg.OperationalError(
            "connection failed: host=private-host user=private-user"
        )), redirect_stdout(output):
            database_connection.test_connection()
        self.assertIn("Не удалось подключиться", output.getvalue())
        self.assertNotIn("private", output.getvalue())

    def test_reservation_setup_rejects_missing_or_wrong_override_before_connecting(self):
        for target in (None, "RRRT", "other_database"):
            with self.subTest(target=target), patch.dict(os.environ, {}, clear=True), \
                    patch.object(integration, "get_connection") as connect:
                if target is not None:
                    os.environ["DB_NAME"] = target
                case = integration.PostgresReservationTests()
                with self.assertRaisesRegex(RuntimeError, "disposable database override"):
                    case.setUp()
                connect.assert_not_called()

    def test_reservation_setup_checks_actual_database_before_reading_connection_parameters(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.execute.return_value.fetchone.return_value = ("unexpected_database",)
        with patch.dict(os.environ, {"DB_NAME": integration.TEST_DATABASE}), \
                patch.object(integration, "get_connection", return_value=connection):
            case = integration.PostgresReservationTests()
            with self.assertRaisesRegex(RuntimeError, "Unexpected reservation test database"):
                case.setUp()
        self.assertEqual(connection.execute.call_args_list[0].args, ("SET TRANSACTION READ ONLY",))
        connection.info.get_parameters.assert_not_called()
