"""Owner-authorized workspace operations for the shared widgets."""

from collections.abc import Callable
from contextlib import contextmanager

import psycopg

from database.connection import get_connection
from database.queries import (
    ROOM_SORT_COLUMNS, get_room_details, list_payment_rows, list_room_bookings, list_rooms,
    get_guest_details, list_guest_bookings, list_guests,
)
from services.guest_service import (
    BOOKING_HISTORY_LIMIT, PAGE_SIZE as GUEST_PAGE_SIZE, GuestBooking, GuestDetails,
    GuestError, GuestSummary,
)
from services.payment_service import PAYMENT_PAGE_SIZE, PAYMENT_STATUSES, PaymentError, PaymentSummary
from services.permissions import AuthorizationError, Permission, has_permission, require_permissions
from services.room_service import (
    BOOKING_LIMIT, PAGE_SIZE, ROOM_CATEGORIES, ROOM_STATUSES,
    RoomBooking, RoomDataError, RoomDetails, RoomSummary,
)
from services.sessions import AuthenticatedUser


class OwnerWorkspaceService:
    def __init__(self, connection_factory: Callable = get_connection) -> None:
        self._connect = connection_factory

    @contextmanager
    def _read(self, actor: AuthenticatedUser, *permissions: Permission):
        if not has_permission(actor, Permission.VIEW_OWNER_DASHBOARD) or actor.user_role != "owner":
            raise AuthorizationError("Owner workspace access denied")
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            require_permissions(actor, (Permission.VIEW_OWNER_DASHBOARD, *permissions), cursor=cursor)
            yield cursor

    def list_rooms(
        self, *, actor: AuthenticatedUser, search: str = "", status: str | None = None,
        sort_by: str = "number", descending: bool = False, page: int = 0,
        category_matches: tuple[str, ...] = (),
    ) -> tuple[tuple[RoomSummary, ...], bool]:
        if (status is not None and status not in ROOM_STATUSES) or sort_by not in ROOM_SORT_COLUMNS:
            raise ValueError("Unsupported room status or sort")
        if type(page) is not int or page < 0 or any(category not in ROOM_CATEGORIES for category in category_matches):
            raise ValueError("Invalid room page or category")
        try:
            with self._read(actor, Permission.VIEW_ROOMS) as cursor:
                rows = list_rooms(
                    cursor, search=search.strip()[:80], status=status, sort_by=sort_by,
                    descending=descending, offset=page * PAGE_SIZE, limit=PAGE_SIZE + 1,
                    category_matches=category_matches,
                )
            return tuple(RoomSummary(*row) for row in rows[:PAGE_SIZE]), len(rows) > PAGE_SIZE
        except psycopg.Error:
            raise RoomDataError("Room data is temporarily unavailable") from None

    def get_details(self, *, actor: AuthenticatedUser, room_id: int) -> RoomDetails | None:
        if type(room_id) is not int or not 1 <= room_id <= 2_147_483_647:
            raise ValueError("Room ID must be positive")
        try:
            with self._read(actor, Permission.VIEW_ROOMS, Permission.VIEW_BOOKINGS) as cursor:
                row = get_room_details(cursor, room_id)
                if row is None:
                    return None
                bookings = list_room_bookings(cursor, room_id, limit=BOOKING_LIMIT)
            return RoomDetails(RoomSummary(*row[:7]), *row[7:],
                               tuple(RoomBooking(*booking) for booking in bookings))
        except psycopg.Error:
            raise RoomDataError("Room data is temporarily unavailable") from None

    def list_payments(
        self, *, actor: AuthenticatedUser, status: str | None = None, page: int = 0,
    ) -> tuple[tuple[PaymentSummary, ...], bool]:
        if status is not None and status not in PAYMENT_STATUSES:
            raise PaymentError("payment_error_filter")
        if type(page) is not int or page < 0:
            raise PaymentError("payment_error_filter")
        try:
            with self._read(
                actor, Permission.VIEW_PAYMENTS, Permission.VIEW_BOOKINGS, Permission.VIEW_GUEST_INFORMATION,
            ) as cursor:
                rows = list_payment_rows(
                    cursor, status=status, limit=PAYMENT_PAGE_SIZE + 1, offset=page * PAYMENT_PAGE_SIZE,
                )
            return tuple(PaymentSummary(*row) for row in rows[:PAYMENT_PAGE_SIZE]), len(rows) > PAYMENT_PAGE_SIZE
        except psycopg.Error:
            raise PaymentError("payment_error_load") from None


class OwnerGuestService:
    """Read-only guest directory with Owner authorization, separate from Reception."""

    def __init__(self, connection_factory: Callable = get_connection) -> None:
        self._connect = connection_factory

    @contextmanager
    def _authorized_cursor(self, actor: AuthenticatedUser, *permissions: Permission):
        if not has_permission(actor, Permission.VIEW_OWNER_DASHBOARD) or actor.user_role != "owner":
            raise AuthorizationError("Owner workspace access denied")
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                require_permissions(
                    actor, (Permission.VIEW_OWNER_DASHBOARD, *permissions),
                    cursor=cursor,
                )
                yield cursor
        except psycopg.Error:
            raise GuestError("guest_error_load") from None

    def list_guests(self, *, actor: AuthenticatedUser, search="", after_id=None):
        with self._authorized_cursor(actor, Permission.VIEW_GUEST_INFORMATION) as cursor:
            rows = list_guests(
                cursor, search=" ".join(search.split())[:120], after_id=after_id,
                limit=GUEST_PAGE_SIZE + 1,
            )
        return tuple(GuestSummary(*row) for row in rows[:GUEST_PAGE_SIZE]), len(rows) > GUEST_PAGE_SIZE

    def get_details(self, *, actor: AuthenticatedUser, guest_id: int) -> GuestDetails | None:
        with self._authorized_cursor(
            actor, Permission.VIEW_GUEST_INFORMATION, Permission.VIEW_BOOKINGS,
        ) as cursor:
            row = get_guest_details(cursor, guest_id)
            if row is None:
                return None
            bookings = list_guest_bookings(cursor, guest_id, limit=BOOKING_HISTORY_LIMIT)
        return GuestDetails(
            GuestSummary(*row[:6]), *row[6:], tuple(GuestBooking(*booking) for booking in bookings),
        )

