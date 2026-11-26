"""Read-only room directory and details for Reception."""

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import psycopg

from database.connection import get_connection
from database.queries import ROOM_SORT_COLUMNS, get_room_details, list_room_bookings, list_rooms
from database.queries import (
    get_reservation_room, lock_employee_for_account, lock_open_cleaning_jobs,
    make_cleaned_room_available, record_cleaning_completion, room_has_current_reservation,
)
from services.permissions import Permission, require_permissions
from services.reception_service import require_reception_session
from services.sessions import AuthenticatedUser


ROOM_STATUSES = ("available", "occupied", "reserved", "cleaning", "maintenance")
ROOM_CATEGORIES = ("Economy", "Business", "Luxury")
PAGE_SIZE = 30
BOOKING_LIMIT = 10


class RoomDataError(Exception):
    """Room data could not be read."""


class CleaningError(Exception):
    """Safe localization key for a rejected cleaning completion."""


@dataclass(frozen=True, slots=True)
class RoomSummary:
    room_id: int
    number: str
    category: str
    floor: int
    capacity: int
    nightly_rate: Decimal
    status: str


@dataclass(frozen=True, slots=True)
class RoomBooking:
    booking_id: int
    arrival: date
    departure: date
    status: str


@dataclass(frozen=True, slots=True)
class RoomDetails:
    room: RoomSummary
    last_cleaned: date | None
    description: str | None
    bookings: tuple[RoomBooking, ...]


class RoomService:
    def __init__(self, connection_factory: Callable = get_connection) -> None:
        self._connect = connection_factory

    def complete_cleaning(self, *, actor: AuthenticatedUser, room_id: int) -> None:
        require_reception_session(actor, Permission.COMPLETE_CLEANING)
        if type(room_id) is not int or not 1 <= room_id <= 2_147_483_647:
            raise CleaningError("cleaning_invalid")
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
                lock_employee_for_account(cursor, actor.employee_id, shared=True)
                require_permissions(
                    actor, (Permission.COMPLETE_CLEANING, Permission.VIEW_ROOMS, Permission.VIEW_BOOKINGS),
                    cursor=cursor, lock_account=True,
                )
                room = get_reservation_room(cursor, room_id, lock=True)
                if room is None or room[6] != "cleaning":
                    raise CleaningError("cleaning_invalid")
                if room_has_current_reservation(cursor, room_id):
                    raise CleaningError("cleaning_conflict")
                jobs = lock_open_cleaning_jobs(cursor, room_id)
                if len(jobs) > 1:
                    raise CleaningError("cleaning_multiple_jobs")
                require_reception_session(actor, Permission.COMPLETE_CLEANING)
                record_cleaning_completion(cursor, room_id, actor.employee_id, jobs[0][0] if jobs else None)
                if not make_cleaned_room_available(cursor, room_id):
                    raise CleaningError("cleaning_invalid")
        except psycopg.Error:
            raise CleaningError("cleaning_save_error") from None

    @contextmanager
    def _read(self, actor: AuthenticatedUser, *permissions: Permission):
        require_reception_session(actor, Permission.VIEW_ROOMS)
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                require_permissions(actor, (Permission.VIEW_ROOMS, *permissions), cursor=cursor)
                yield cursor
        except psycopg.Error:
            raise RoomDataError("Room data is temporarily unavailable") from None

    def list_rooms(
        self, *, actor: AuthenticatedUser, search: str = "", status: str | None = None,
        sort_by: str = "number", descending: bool = False, page: int = 0,
        category_matches: tuple[str, ...] = (),
    ) -> tuple[tuple[RoomSummary, ...], bool]:
        if (status is not None and status not in ROOM_STATUSES) or sort_by not in ROOM_SORT_COLUMNS:
            raise ValueError("Unsupported room status or sort")
        if page < 0 or any(category not in ROOM_CATEGORIES for category in category_matches):
            raise ValueError("Invalid room page or category")
        with self._read(actor) as cursor:
            rows = list_rooms(cursor, search=search.strip()[:80], status=status, sort_by=sort_by,
                              descending=descending, offset=page * PAGE_SIZE, limit=PAGE_SIZE + 1,
                              category_matches=category_matches)
        return tuple(RoomSummary(*row) for row in rows[:PAGE_SIZE]), len(rows) > PAGE_SIZE

    def get_details(self, *, actor: AuthenticatedUser, room_id: int) -> RoomDetails | None:
        with self._read(actor, Permission.VIEW_BOOKINGS) as cursor:
            row = get_room_details(cursor, room_id)
            if row is None:
                return None
            bookings = list_room_bookings(cursor, room_id, limit=BOOKING_LIMIT)
        return RoomDetails(RoomSummary(*row[:7]), *row[7:],
                           tuple(RoomBooking(*booking) for booking in bookings))
