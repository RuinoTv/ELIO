from datetime import date
from decimal import Decimal
import unittest
from unittest.mock import MagicMock

import psycopg

from services.permissions import AuthorizationError
from services.room_service import PAGE_SIZE, RoomDataError, RoomService
from services.sessions import AuthenticatedUser, invalidate_session
from tests.session_fixtures import issue_session


ACTIVE = ("employee", 17, True, "Receptionist", "active", False, 0)
ROOM = (5, "202", "Business", 2, 2, Decimal("10000.00"), "reserved")


class RoomServiceTests(unittest.TestCase):
    def setUp(self):
        self.actor = issue_session(self, 2, "reception", "employee", 17)
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = ACTIVE
        self.connect = MagicMock(return_value=self.connection)
        self.service = RoomService(self.connect)

    def test_directory_authorizes_and_binds_filters_search_and_pagination(self):
        search = "20!'_%"
        self.cursor.fetchall.return_value = [ROOM] * (PAGE_SIZE + 1)
        rooms, more = self.service.list_rooms(
            actor=self.actor, status="reserved", search=search, sort_by="price",
            descending=True, page=2, category_matches=("Business",),
        )
        self.assertEqual(len(rooms), PAGE_SIZE)
        self.assertEqual(rooms[0].number, "202")
        self.assertTrue(more)
        self.assertIn("READ ONLY", self.cursor.execute.call_args_list[0].args[0])
        self.assertEqual(self.cursor.execute.call_args_list[1].args[1], (self.actor.user_id,))
        sql, params = self.cursor.execute.call_args.args
        self.assertIn("ORDER BY cena_za_noch DESC, komnata_id ASC", sql)
        self.assertNotIn(search, sql)
        self.assertEqual(params, ("reserved", "reserved", search, "%20!!'!_!%%", "%20!!'!_!%%",
                                  ["Business"], PAGE_SIZE + 1, 2 * PAGE_SIZE))

    def test_invalid_sort_status_and_page_are_rejected(self):
        for options in ({"sort_by": "status; DROP TABLE rooms"}, {"status": "open"}, {"page": -1}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.service.list_rooms(actor=self.actor, **options)
        self.connect.assert_not_called()

    def test_empty_directory_and_missing_room(self):
        self.cursor.fetchall.return_value = []
        self.assertEqual(self.service.list_rooms(actor=self.actor), ((), False))
        self.cursor.reset_mock()
        self.cursor.fetchone.side_effect = [ACTIVE, None]
        self.assertIsNone(self.service.get_details(actor=self.actor, room_id=5))
        self.cursor.fetchall.assert_not_called()

    def test_details_include_booking_history_without_guest_fields(self):
        self.cursor.fetchone.side_effect = [ACTIVE, (*ROOM, date(2026, 10, 1), "Room description")]
        self.cursor.fetchall.return_value = [(4, date(2026, 11, 1), date(2026, 11, 3), "checked_out")]
        details = self.service.get_details(actor=self.actor, room_id=5)
        self.assertEqual(details.description, "Room description")
        self.assertEqual(details.room.nightly_rate, Decimal("10000.00"))
        self.assertEqual(details.bookings[0].booking_id, 4)
        sql, params = self.cursor.execute.call_args.args
        self.assertIn("WHERE komnata_id = %s", sql)
        self.assertNotIn("gost", sql)
        self.assertEqual(params, (5, 10))

    def test_database_errors_are_wrapped_without_exposing_details(self):
        self.connect.side_effect = psycopg.OperationalError("private diagnostic")
        with self.assertRaises(RoomDataError) as error:
            self.service.list_rooms(actor=self.actor)
        self.assertNotIn("private diagnostic", str(error.exception))

    def test_forged_copied_admin_owner_and_revoked_sessions_fail_before_sql(self):
        invalidate_session(self.actor)
        for actor in (
            self.actor, AuthenticatedUser(2, "reception", "employee", 17),
            issue_session(self, 3, "admin", "admin", 18),
            issue_session(self, 1, "owner", "owner", None),
        ):
            with self.subTest(role=actor.user_role), self.assertRaises(AuthorizationError):
                self.service.get_details(actor=actor, room_id=5)
        self.connect.assert_not_called()

    def test_inactive_account_or_changed_employment_prevents_data_queries(self):
        for state in (("employee", 17, False, "Receptionist", "active", False, 0),
                      ("employee", 17, True, "Receptionist", "on_leave", False, 0),
                      ("employee", 17, True, "Administrator", "active", False, 0)):
            actor = issue_session(self, 2, "reception", "employee", 17)
            self.cursor.reset_mock()
            self.cursor.fetchone.return_value = state
            with self.subTest(state=state), self.assertRaises(AuthorizationError):
                self.service.list_rooms(actor=actor)
            self.assertEqual(self.cursor.execute.call_count, 2)
            self.cursor.fetchall.assert_not_called()
            with self.assertRaises(AuthorizationError):
                self.service.get_details(actor=actor, room_id=5)
            self.assertEqual(self.cursor.execute.call_count, 2)
