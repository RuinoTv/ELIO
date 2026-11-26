"""Owner read authorization and query-adapter tests without database writes."""

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
import unittest
from unittest.mock import MagicMock, Mock, patch

import psycopg

from services.auth_service import AuthService
from services.owner_workspace_service import OwnerWorkspaceService
from services.payment_service import PAYMENT_PAGE_SIZE, PaymentError
from services.permissions import AuthorizationError, OWNER_PERMISSIONS, Permission, ROLE_PERMISSIONS
from services.room_service import PAGE_SIZE, RoomDataError, RoomSummary
from services.sessions import AuthenticatedUser
from tests.session_fixtures import issue_session


OWNER = ("owner", None, True, None, None, False, 0)
ROOM = (5, "202", "Business", 2, 2, Decimal("10000.00"), "reserved")
PAYMENT = (81, 37, "Test", "Guest", Decimal("100"), "card", "paid", datetime(2026, 11, 19, 15))


class OwnerWorkspaceServiceTests(unittest.TestCase):
    def setUp(self):
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = OWNER
        self.connect = Mock(return_value=self.connection)
        self.service = OwnerWorkspaceService(self.connect)

    def operations(self, actor):
        return (
            lambda: self.service.list_rooms(actor=actor),
            lambda: self.service.get_details(actor=actor, room_id=5),
            lambda: self.service.list_payments(actor=actor),
        )

    def test_owner_room_reads_validate_current_account_and_bind_filters_sort_and_page(self):
        self.cursor.fetchall.return_value = [ROOM] * (PAGE_SIZE + 1)
        search = "20!'_%"
        rooms, more = self.service.list_rooms(
            actor=self.owner, search=search, status="reserved", sort_by="price",
            descending=True, page=2, category_matches=("Business",),
        )
        self.assertEqual(rooms[0], RoomSummary(*ROOM))
        self.assertEqual(len(rooms), PAGE_SIZE)
        self.assertTrue(more)
        self.assertIn("READ ONLY", self.cursor.execute.call_args_list[0].args[0])
        self.assertEqual(self.cursor.execute.call_args_list[1].args[1], (1,))
        sql, params = self.cursor.execute.call_args.args
        self.assertNotIn(search, sql)
        self.assertIn("ORDER BY cena_za_noch DESC", sql)
        self.assertEqual(params, ("reserved", "reserved", search, "%20!!'!_!%%", "%20!!'!_!%%",
                                  ["Business"], 31, 60))
        self.connection.__exit__.assert_called_once_with(None, None, None)

    def test_owner_room_details_use_existing_models_and_booking_history(self):
        self.cursor.fetchone.side_effect = [OWNER, (*ROOM, date(2026, 11, 18), "Room description")]
        self.cursor.fetchall.return_value = [(37, date(2026, 11, 19), date(2026, 11, 20), "reserved")]
        details = self.service.get_details(actor=self.owner, room_id=5)
        self.assertEqual(details.room, RoomSummary(*ROOM))
        self.assertEqual(details.description, "Room description")
        self.assertEqual(details.bookings[0].booking_id, 37)
        self.assertEqual(self.cursor.execute.call_args.args[1], (5, 10))

    def test_owner_payment_reads_bind_status_and_pagination(self):
        self.cursor.fetchall.return_value = [PAYMENT] * (PAYMENT_PAGE_SIZE + 1)
        payments, more = self.service.list_payments(actor=self.owner, status="paid", page=1)
        self.assertEqual(len(payments), PAYMENT_PAGE_SIZE)
        self.assertTrue(more)
        self.assertEqual((payments[0].payment_id, payments[0].booking_id, payments[0].amount),
                         (81, 37, Decimal("100")))
        self.assertEqual(self.cursor.execute.call_args.args[1], ("paid", "paid", 31, 30))
        self.assertIn("READ ONLY", self.cursor.execute.call_args_list[0].args[0])

    def test_invalid_and_non_owner_sessions_fail_before_connection(self):
        revoked = issue_session(self, 9, "revoked", "owner", None)
        AuthService.logout(revoked)
        actors = (
            None, object(), AuthenticatedUser(1, "owner", "owner", None), replace(self.owner), revoked,
            issue_session(self, 2, "reception", "employee", 17),
            issue_session(self, 3, "admin", "admin", 19),
            issue_session(self, 4, "pending", "owner", None, pending=True),
        )
        for actor in actors:
            for operation in self.operations(actor):
                with self.subTest(actor=actor), self.assertRaises(AuthorizationError):
                    operation()
        self.connect.assert_not_called()

    def test_current_owner_state_is_revalidated_and_invalidated(self):
        for state in (
            None, ("owner", None, False, None, None, False, 0),
            ("owner", None, True, None, None, True, 0),
            ("owner", None, True, None, None, False, 1),
            ("employee", 17, True, "Receptionist", "active", False, 0),
        ):
            for index in range(3):
                actor = issue_session(self, 1, "owner", "owner", None)
                self.cursor.fetchone.return_value = state
                self.cursor.fetchall.reset_mock()
                with self.subTest(state=state, operation=index), self.assertRaises(AuthorizationError):
                    self.operations(actor)[index]()
                self.cursor.fetchall.assert_not_called()
                # Restoring the database claim cannot revive an invalidated session.
                self.cursor.fetchone.return_value = OWNER
                with self.assertRaises(AuthorizationError):
                    self.operations(actor)[index]()

    def test_each_data_permission_is_required(self):
        for permission, operation in (
            (Permission.VIEW_OWNER_DASHBOARD, 0), (Permission.VIEW_ROOMS, 0),
            (Permission.VIEW_BOOKINGS, 1), (Permission.VIEW_PAYMENTS, 2),
            (Permission.VIEW_BOOKINGS, 2), (Permission.VIEW_GUEST_INFORMATION, 2),
        ):
            with self.subTest(permission=permission), patch.dict(
                ROLE_PERMISSIONS, owner=OWNER_PERMISSIONS - {permission}
            ), self.assertRaises(AuthorizationError):
                self.operations(self.owner)[operation]()
        self.cursor.fetchall.assert_not_called()

    def test_empty_rooms_payments_and_missing_room(self):
        self.cursor.fetchall.return_value = []
        self.assertEqual(self.service.list_rooms(actor=self.owner), ((), False))
        self.assertEqual(self.service.list_payments(actor=self.owner), ((), False))
        self.cursor.fetchone.side_effect = [OWNER, None]
        self.assertIsNone(self.service.get_details(actor=self.owner, room_id=5))

    def test_database_errors_are_safe_and_match_shared_widget_contracts(self):
        self.connect.side_effect = psycopg.OperationalError("private diagnostics")
        for operation in self.operations(self.owner)[:2]:
            with self.assertRaises(RoomDataError) as error:
                operation()
            self.assertNotIn("private", str(error.exception))
            self.assertTrue(error.exception.__suppress_context__)
        with self.assertRaisesRegex(PaymentError, "^payment_error_load$"):
            self.service.list_payments(actor=self.owner)

    def test_invalid_filter_sort_page_and_identifiers_are_rejected(self):
        for values in ({"sort_by": "price;DROP TABLE rooms"}, {"status": "unknown"}, {"page": -1},
                       {"page": True}, {"category_matches": ("Suite",)}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.service.list_rooms(actor=self.owner, **values)
        for values in ({"status": "unknown"}, {"page": -1}, {"page": True}):
            with self.subTest(values=values), self.assertRaises(PaymentError):
                self.service.list_payments(actor=self.owner, **values)
        for room_id in (None, True, -1, "5", 2_147_483_648):
            with self.assertRaises(ValueError):
                self.service.get_details(actor=self.owner, room_id=room_id)
        self.connect.assert_not_called()
