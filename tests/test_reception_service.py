import unittest
from unittest.mock import MagicMock, patch

import psycopg

from services.permissions import AuthorizationError
from services.reception_service import ReceptionUnavailableError, verify_reception_access
from tests.session_fixtures import issue_session


class ReceptionAccessTests(unittest.TestCase):
    def test_entry_checks_current_employment_and_account(self) -> None:
        employee = issue_session(self, 2, "reception", "employee", 17)
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = connection.cursor.return_value.__enter__.return_value
        with patch("services.reception_service.get_connection", return_value=connection):
            cursor.fetchone.return_value = ("employee", 17, True, "Receptionist", "active", False, 0)
            verify_reception_access(employee)
            cursor.fetchone.return_value = ("employee", 17, True, "Receptionist", "on_leave", False, 0)
            with self.assertRaises(AuthorizationError):
                verify_reception_access(employee)

    def test_entry_reports_unavailable_database(self) -> None:
        employee = issue_session(self, 2, "reception", "employee", 17)
        with patch("services.reception_service.get_connection", side_effect=psycopg.OperationalError):
            with self.assertRaises(ReceptionUnavailableError):
                verify_reception_access(employee)
