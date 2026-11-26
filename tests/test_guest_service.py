from dataclasses import replace
from datetime import date
import unittest
from unittest.mock import MagicMock, patch

import psycopg

from database.queries import list_guests
from services.guest_service import GuestError, GuestRegistration, GuestService, PAGE_SIZE
from services.permissions import AuthorizationError
from services.sessions import AuthenticatedUser
from tests.session_fixtures import issue_session


GUEST = GuestRegistration(" Алия ", "Омарова", date(1990, 1, 1), "+77001234567",
                          "guest@example.test", "test-document", "Казахстан", "Алматы")
SUMMARY = (7, "Алия", "Омарова", "+7 700 123 45 67", "guest@example.test", date(2026, 1, 1))
ACTIVE = ("employee", 17, True, "Receptionist", "active", False, 0)


class GuestServiceTests(unittest.TestCase):
    def setUp(self):
        self.actor = issue_session(self, 2, "reception", "employee", 17)
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = ACTIVE
        self.connect = MagicMock(return_value=self.connection)
        self.service = GuestService(self.connect)

    def test_reception_directory_is_authorized_and_bounded(self):
        self.cursor.fetchall.return_value = [(index, *SUMMARY[1:]) for index in range(PAGE_SIZE + 1)]
        guests, more = self.service.list_guests(actor=self.actor, search="  Алия   Омарова ")
        self.assertEqual(len(guests), PAGE_SIZE)
        self.assertTrue(more)
        self.assertEqual(self.cursor.execute.call_args_list[1].args[1], (self.actor.user_id,))
        self.assertEqual(self.cursor.execute.call_args.args[1][-1], PAGE_SIZE + 1)
        self.assertNotIn("nomer_dokumenta", self.cursor.execute.call_args.args[0])

    def test_search_binds_values_and_escapes_like_wildcards(self):
        query = "x!'_%"
        list_guests(self.cursor, search=query, after_id=7, limit=31)
        sql, params = self.cursor.execute.call_args.args
        self.assertNotIn(query, sql)
        self.assertIn("concat_ws(' ', familiya, imya)", sql)
        self.assertEqual(params, (7, 7, query, *(["%x!!'!_!%%"] * 6), 31))

    def test_forged_admin_and_owner_sessions_cannot_read_or_register(self):
        for actor in (
            AuthenticatedUser(2, "reception", "employee", 17),
            issue_session(self, 3, "admin", "admin", 19),
            issue_session(self, 1, "owner", "owner", None),
        ):
            for operation in (
                lambda: self.service.list_guests(actor=actor),
                lambda: self.service.get_details(actor=actor, guest_id=7),
                lambda: self.service.register(actor=actor, guest=GUEST),
            ):
                with self.assertRaises(AuthorizationError):
                    operation()
        self.connect.assert_not_called()

    def test_inactive_reception_is_denied_and_session_stays_revoked(self):
        self.cursor.fetchone.return_value = ("employee", 17, True, "Receptionist", "on_leave", False, 0)
        with patch("services.guest_service.get_guest_details") as details:
            with self.assertRaises(AuthorizationError):
                self.service.get_details(actor=self.actor, guest_id=7)
        details.assert_not_called()
        self.cursor.fetchone.return_value = ACTIVE
        with self.assertRaises(AuthorizationError):
            self.service.list_guests(actor=self.actor)
        self.connect.assert_called_once()

    def test_details_returns_related_bookings_without_document_number(self):
        self.cursor.fetchone.side_effect = [ACTIVE, (*SUMMARY, date(1990, 1, 1), "Казахстан", "Алматы")]
        self.cursor.fetchall.return_value = [(3, "201", date(2026, 1, 4), date(2026, 1, 6), "cancelled")]
        details = self.service.get_details(actor=self.actor, guest_id=7)
        self.assertEqual(details.summary.guest_id, 7)
        self.assertEqual(details.bookings[0].booking_id, 3)
        self.assertNotIn("nomer_dokumenta", self.cursor.execute.call_args_list[-2].args[0])
        self.assertEqual(self.cursor.execute.call_args.args[1], (7, 20))

    def test_registration_rejects_missing_and_invalid_fields(self):
        for changes, key in (
            ({"document_number": " "}, "guest_error_required"),
            ({"email": "no-at-sign"}, "guest_error_email"),
            ({"phone": "+770000000"}, "guest_error_phone"),
            ({"first_name": "a" * 61}, "guest_error_length"),
            ({"birth_date": None}, "guest_error_birth_date"),
        ):
            with self.subTest(changes=changes), patch("services.guest_service.insert_guest") as insert:
                with self.assertRaisesRegex(GuestError, key):
                    self.service.register(actor=self.actor, guest=replace(GUEST, **changes))
                insert.assert_not_called()

    def test_registration_inserts_normalized_data_and_exits_transaction(self):
        self.cursor.fetchone.side_effect = [ACTIVE, (7,)]
        self.assertEqual(self.service.register(actor=self.actor, guest=GUEST), 7)
        sql, params = self.cursor.execute.call_args.args
        self.assertIn("RETURNING gost_id", sql)
        self.assertNotIn("test-document", sql)
        self.assertEqual(params[0], "Алия")
        self.assertEqual(params[3], "+7 700 123 45 67")
        self.connection.__exit__.assert_called_once_with(None, None, None)

    def test_unique_and_check_violations_are_safe_and_rollback(self):
        for name, error_type, key in (
            ("guests_telefon_key", psycopg.errors.UniqueViolation, "guest_error_duplicate_phone"),
            ("guests_pochta_key", psycopg.errors.UniqueViolation, "guest_error_duplicate_email"),
            ("guests_nomer_dokumenta_key", psycopg.errors.UniqueViolation, "guest_error_duplicate_document"),
            ("chk_guest_adult_at_registration", psycopg.errors.CheckViolation, "guest_error_birth_date"),
        ):
            class ConstraintFailure(error_type):
                @property
                def diag(self):
                    return MagicMock(constraint_name=name)

            with self.subTest(name=name), patch("services.guest_service.insert_guest",
                                                 side_effect=ConstraintFailure("secret-document")):
                with self.assertRaises(GuestError) as error:
                    self.service.register(actor=self.actor, guest=GUEST)
                self.assertEqual(str(error.exception), key)
                self.assertTrue(error.exception.__suppress_context__)
                self.assertIs(self.connection.__exit__.call_args.args[0], ConstraintFailure)
