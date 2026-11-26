"""Mocked Reception lifecycle tests. No database connections are opened."""

from datetime import date, timedelta
from decimal import Decimal
import unittest
from unittest.mock import MagicMock, patch

import psycopg

from database import queries
from services import booking_service
from services.auth_service import AuthService
from services.booking_service import BookingService, BookingTransitionError
from services.permissions import AuthorizationError, Permission, RECEPTION_PERMISSIONS, ROLE_PERMISSIONS
from services.sessions import AuthenticatedUser
from tests.session_fixtures import issue_session


TODAY = date(2026, 11, 19)
ACTIVE = ("employee", 17, True, "Receptionist", "active", False, 0)
ROOM = (3, "103", "Economy", 1, 3, Decimal("15000"), "reserved")


class BookingTransitionTests(unittest.TestCase):
    def setUp(self):
        self.actor = self.issue()
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = ACTIVE
        self.connect = MagicMock(return_value=self.connection)
        self.service = BookingService(self.connect)
        self.employee = self.mock("lock_employee_for_account")
        self.room_id = self.mock("get_booking_room_id", 3)
        self.room = self.mock("get_reservation_room", ROOM)
        self.booking = self.mock("lock_booking_for_transition", (3, "reserved", TODAY, TODAY))
        self.other_guest = self.mock("room_has_other_checked_in_booking", False)
        self.update_booking = self.mock("update_booking_transition", True)
        self.update_room = self.mock("update_room_transition", True)

    def issue(self, **kwargs):
        return issue_session(self, 2, "reception", "employee", 17, **kwargs)

    def mock(self, name, value=None):
        return self.enterContext(patch.object(booking_service, name, return_value=value))

    def check_in(self, actor=None, booking_id=11):
        return self.service.check_in(actor=self.actor if actor is None else actor, booking_id=booking_id)

    def checkout_state(self):
        self.booking.return_value = (3, "checked_in", TODAY, TODAY)
        self.room.return_value = (*ROOM[:-1], "occupied")

    def test_check_in_updates_both_states_and_commits(self):
        self.check_in()
        self.employee.assert_called_once_with(self.cursor, 17, shared=True)
        self.room.assert_called_once_with(self.cursor, 3, lock=True)
        self.booking.assert_called_once_with(self.cursor, 11)
        self.assertIn("FOR SHARE OF u", self.cursor.execute.call_args.args[0])
        self.update_booking.assert_called_once_with(self.cursor, 11, "reserved", "checked_in")
        self.update_room.assert_called_once_with(self.cursor, 3, "reserved", "occupied")
        self.connection.__exit__.assert_called_once_with(None, None, None)

    def test_check_out_updates_both_states_and_commits(self):
        self.checkout_state()
        self.service.check_out(actor=self.actor, booking_id=11)
        self.update_booking.assert_called_once_with(self.cursor, 11, "checked_in", "checked_out")
        self.update_room.assert_called_once_with(self.cursor, 3, "occupied", "cleaning")
        self.connection.__exit__.assert_called_once_with(None, None, None)

    def test_room_locks_precede_booking_locks(self):
        calls = []
        self.room.side_effect = lambda *args, **kwargs: calls.append("room") or ROOM
        self.booking.side_effect = lambda *args: calls.append("booking") or (3, "reserved", TODAY, TODAY)
        self.check_in()
        self.assertEqual(calls, ["room", "booking"])

    def test_available_room_is_supported_without_changing_reservation_creation(self):
        self.room.return_value = (*ROOM[:-1], "available")
        self.check_in()
        self.update_room.assert_called_once_with(self.cursor, 3, "available", "occupied")

    def test_check_in_rejects_all_other_and_repeated_booking_states(self):
        for state in ("checked_in", "checked_out", "cancelled"):
            self.booking.return_value = (3, state, TODAY, TODAY)
            with self.subTest(state=state), self.assertRaisesRegex(
                BookingTransitionError, "booking_transition_invalid"
            ):
                self.check_in()
        self.update_booking.assert_not_called()
        self.update_room.assert_not_called()

    def test_check_out_rejects_all_other_and_repeated_booking_states(self):
        self.checkout_state()
        for state in ("reserved", "checked_out", "cancelled"):
            self.booking.return_value = (3, state, TODAY, TODAY)
            with self.subTest(state=state), self.assertRaisesRegex(
                BookingTransitionError, "booking_transition_invalid"
            ):
                self.service.check_out(actor=self.actor, booking_id=11)
        self.update_booking.assert_not_called()
        self.update_room.assert_not_called()

    def test_early_check_in_rejected_using_database_date(self):
        self.booking.return_value = (3, "reserved", TODAY + timedelta(days=1), TODAY)
        with self.assertRaisesRegex(BookingTransitionError, "booking_transition_early"):
            self.check_in()
        self.update_booking.assert_not_called()
        self.assertIs(self.connection.__exit__.call_args.args[0], BookingTransitionError)

    def test_invalid_room_states_and_another_checked_in_guest_are_rejected(self):
        for state in ("occupied", "maintenance", "cleaning"):
            self.room.return_value = (*ROOM[:-1], state)
            with self.subTest(state=state), self.assertRaisesRegex(
                BookingTransitionError, "booking_transition_room"
            ):
                self.check_in()
        self.room.return_value = ROOM
        self.other_guest.return_value = True
        with self.assertRaisesRegex(BookingTransitionError, "booking_transition_room"):
            self.check_in()
        self.checkout_state()
        with self.assertRaisesRegex(BookingTransitionError, "booking_transition_room"):
            self.service.check_out(actor=self.actor, booking_id=11)
        self.update_booking.assert_not_called()

    def test_check_out_requires_occupied_room(self):
        self.booking.return_value = (3, "checked_in", TODAY, TODAY)
        with self.assertRaisesRegex(BookingTransitionError, "booking_transition_room"):
            self.service.check_out(actor=self.actor, booking_id=11)
        self.update_booking.assert_not_called()

    def test_missing_or_reassigned_booking_is_rejected(self):
        self.room_id.return_value = None
        with self.assertRaisesRegex(BookingTransitionError, "booking_transition_missing"):
            self.check_in()
        self.room.assert_not_called()
        self.room_id.return_value = 3
        self.booking.return_value = None
        with self.assertRaisesRegex(BookingTransitionError, "booking_transition_missing"):
            self.check_in()
        self.booking.return_value = (4, "reserved", TODAY, TODAY)
        with self.assertRaisesRegex(BookingTransitionError, "booking_transition_conflict"):
            self.check_in()
        self.update_booking.assert_not_called()

    def test_invalid_ids_do_not_open_a_connection(self):
        for booking_id in (0, -1, True, "11", None, 2_147_483_648):
            with self.subTest(booking_id=booking_id), self.assertRaises(BookingTransitionError):
                self.check_in(booking_id=booking_id)
        self.connect.assert_not_called()

    def test_missing_forged_revoked_pending_owner_and_admin_sessions_cannot_write(self):
        revoked = self.issue()
        AuthService.logout(revoked)
        actors = (
            None, AuthenticatedUser(2, "reception", "employee", 17), revoked, self.issue(pending=True),
            issue_session(self, 1, "owner", "owner", None),
            issue_session(self, 3, "admin", "admin", 19),
        )
        for actor in actors:
            for method in (self.service.check_in, self.service.check_out):
                with self.subTest(actor=actor, method=method.__name__), self.assertRaises(AuthorizationError):
                    method(actor=actor, booking_id=11)
        self.connect.assert_not_called()

    def test_missing_transition_permission_is_rejected(self):
        with patch.dict(ROLE_PERMISSIONS, employee=RECEPTION_PERMISSIONS - {Permission.CHECK_IN}):
            with self.assertRaises(AuthorizationError):
                self.check_in()
        with patch.dict(ROLE_PERMISSIONS, employee=RECEPTION_PERMISSIONS - {Permission.CHECK_OUT}):
            with self.assertRaises(AuthorizationError):
                self.service.check_out(actor=self.actor, booking_id=11)
        self.connect.assert_not_called()

    def test_inactive_accounts_employment_and_stale_claims_cannot_write(self):
        for state in (
            None,
            ("employee", 17, False, "Receptionist", "active", False, 0),
            ("employee", 17, True, "Receptionist", "on_leave", False, 0),
            ("employee", 17, True, "Manager", "active", False, 0),
            ("employee", 17, True, "Receptionist", "active", True, 0),
            ("employee", 17, True, "Receptionist", "active", False, 1),
        ):
            for method in (self.service.check_in, self.service.check_out):
                self.cursor.fetchone.return_value = state
                with self.subTest(state=state, method=method.__name__), self.assertRaises(AuthorizationError):
                    method(actor=self.issue(), booking_id=11)
        self.room_id.assert_not_called()
        self.update_booking.assert_not_called()

    def test_either_guarded_update_failure_rolls_back_and_stops(self):
        self.update_booking.return_value = False
        with self.assertRaisesRegex(BookingTransitionError, "booking_transition_conflict"):
            self.check_in()
        self.update_room.assert_not_called()
        self.assertIs(self.connection.__exit__.call_args.args[0], BookingTransitionError)
        self.update_booking.return_value = True
        self.update_room.return_value = False
        with self.assertRaisesRegex(BookingTransitionError, "booking_transition_conflict"):
            self.check_in()
        self.assertIs(self.connection.__exit__.call_args.args[0], BookingTransitionError)

    def test_sql_failures_in_either_write_are_safe_and_rollback(self):
        for update in (self.update_booking, self.update_room):
            with self.subTest(update=update):
                update.side_effect = psycopg.errors.CheckViolation("private diagnostics")
                with self.assertRaisesRegex(BookingTransitionError, "^booking_transition_db_error$") as error:
                    self.check_in()
                self.assertTrue(error.exception.__suppress_context__)
                self.assertIs(self.connection.__exit__.call_args.args[0], psycopg.errors.CheckViolation)
                update.side_effect = None

    def test_conflicts_and_deadlocks_are_safe_errors(self):
        for error in (psycopg.errors.ExclusionViolation, psycopg.errors.DeadlockDetected,
                      psycopg.errors.SerializationFailure, psycopg.errors.LockNotAvailable):
            with self.subTest(error=error), self.assertRaisesRegex(
                BookingTransitionError, "booking_transition_conflict"
            ):
                self.update_booking.side_effect = error("private diagnostics")
                self.check_in()


class BookingTransitionQueryTests(unittest.TestCase):
    def test_status_updates_bind_every_value_and_check_affected_rows(self):
        cursor = MagicMock()
        cursor.rowcount = 1
        payload = "reserved'; DELETE FROM bookings; --"
        self.assertTrue(queries.update_booking_transition(cursor, 11, payload, "checked_in"))
        sql, params = cursor.execute.call_args.args
        self.assertNotIn(payload, sql)
        self.assertEqual(params, ("checked_in", 11, payload))
        self.assertTrue(queries.update_room_transition(cursor, 3, payload, "occupied"))
        sql, params = cursor.execute.call_args.args
        self.assertNotIn(payload, sql)
        self.assertEqual(params, ("occupied", 3, payload))
        cursor.rowcount = 0
        self.assertFalse(queries.update_booking_transition(cursor, 11, "reserved", "checked_in"))
        self.assertFalse(queries.update_room_transition(cursor, 3, "reserved", "occupied"))

    def test_booking_lock_binds_id_and_reads_current_date(self):
        cursor = MagicMock()
        cursor.fetchone.return_value = (3, "reserved", TODAY, TODAY)
        self.assertEqual(queries.lock_booking_for_transition(cursor, 11), (3, "reserved", TODAY, TODAY))
        sql, params = cursor.execute.call_args.args
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("CURRENT_DATE", sql)
        self.assertEqual(params, (11,))
