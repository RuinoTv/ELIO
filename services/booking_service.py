"""Booking reads and authorized Reception check-in/check-out operations."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

import psycopg

from database.connection import get_connection
from database.queries import (
    BOOKING_SORT_COLUMNS,
    get_booking_room_id,
    get_booking_details as query_booking_details,
    get_reservation_room,
    list_booking_payments,
    list_booking_rows,
    lock_booking_for_transition,
    lock_employee_for_account,
    room_has_other_checked_in_booking,
    update_booking_transition,
    update_room_transition,
)
from services.auth_service import AuthenticatedUser
from services.permissions import Permission, require_permission, require_permissions
from services.reception_service import require_reception_session

BOOKING_STATUSES = ("reserved", "checked_in", "checked_out", "cancelled")
BOOKING_SORT_DIRECTIONS = ("asc", "desc")


class BookingDataError(Exception):
    """Raised when booking information cannot be loaded from PostgreSQL."""


class BookingTransitionError(Exception):
    """Safe localization key for a rejected or failed booking transition."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class BookingSummary:
    booking_id: int
    guest_first_name: str | None
    guest_last_name: str | None
    room_number: str | None
    check_in: date | None
    check_out: date | None
    total_price: Decimal
    status: str
    created_at: date | None


@dataclass(frozen=True, slots=True)
class BookingPayment:
    payment_id: int
    payment_date: datetime | None
    amount: Decimal
    method: str
    status: str
    transaction_number: str | None


@dataclass(frozen=True, slots=True)
class BookingDetails:
    booking_id: int
    created_at: date | None
    guest_first_name: str | None
    guest_last_name: str | None
    guest_phone: str | None
    guest_email: str | None
    room_number: str | None
    room_category: str | None
    room_floor: int | None
    room_capacity: int | None
    room_nightly_rate: Decimal
    check_in: date | None
    check_out: date | None
    adults: int
    children: int
    total_price: Decimal
    status: str
    special_wishes: str | None
    payments: tuple[BookingPayment, ...]


class BookingService:
    """Read bookings and atomically update booking/room lifecycle states."""

    def __init__(self, connection_factory: Callable = get_connection) -> None:
        self._connection_factory = connection_factory

    def check_in(self, *, actor: AuthenticatedUser, booking_id: int) -> None:
        self._transition(actor, booking_id, check_in=True)

    def check_out(self, *, actor: AuthenticatedUser, booking_id: int) -> None:
        self._transition(actor, booking_id, check_in=False)

    def _transition(self, actor: AuthenticatedUser, booking_id: int, *, check_in: bool) -> None:
        permission = Permission.CHECK_IN if check_in else Permission.CHECK_OUT
        require_reception_session(actor, permission)
        if type(booking_id) is not int or not 1 <= booking_id <= 2_147_483_647:
            raise BookingTransitionError("booking_transition_missing")
        expected = "reserved" if check_in else "checked_in"
        target = "checked_in" if check_in else "checked_out"
        try:
            with self._connection_factory() as connection, connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
                # Use the same employee/account/room lock order as reservations.
                lock_employee_for_account(cursor, actor.employee_id, shared=True)
                require_permissions(
                    actor, (permission, Permission.VIEW_BOOKINGS, Permission.VIEW_ROOMS),
                    cursor=cursor, lock_account=True,
                )
                room_id = get_booking_room_id(cursor, booking_id)
                if room_id is None:
                    raise BookingTransitionError("booking_transition_missing")
                room = get_reservation_room(cursor, room_id, lock=True)
                booking = lock_booking_for_transition(cursor, booking_id)
                if booking is None:
                    raise BookingTransitionError("booking_transition_missing")
                if booking[0] != room_id:
                    raise BookingTransitionError("booking_transition_conflict")
                if booking[1] != expected:
                    raise BookingTransitionError("booking_transition_invalid")
                if check_in and booking[3] < booking[2]:
                    raise BookingTransitionError("booking_transition_early")
                # Reservations preserve operational status, so a free room can
                # legitimately still be 'available' when its guest arrives.
                valid_room_states = ("available", "reserved") if check_in else ("occupied",)
                if room is None or room[6] not in valid_room_states:
                    raise BookingTransitionError("booking_transition_room")
                if room_has_other_checked_in_booking(cursor, room_id, booking_id):
                    raise BookingTransitionError("booking_transition_room")
                require_reception_session(actor, permission)
                if not update_booking_transition(cursor, booking_id, expected, target):
                    raise BookingTransitionError("booking_transition_conflict")
                room_target = "occupied" if check_in else "cleaning"
                if not update_room_transition(cursor, room_id, room[6], room_target):
                    raise BookingTransitionError("booking_transition_conflict")
        except psycopg.Error as error:
            if error.sqlstate in ("23P01", "40001", "40P01", "55P03"):
                raise BookingTransitionError("booking_transition_conflict") from None
            raise BookingTransitionError("booking_transition_db_error") from None

    def list_bookings(
        self,
        *,
        actor: AuthenticatedUser,
        search: str = "",
        status: str | None = None,
        sort_by: str = "created_at",
        sort_direction: str = "desc",
    ) -> tuple[BookingSummary, ...]:
        if status is not None and status not in BOOKING_STATUSES:
            raise ValueError("Unsupported booking status")
        if sort_by not in BOOKING_SORT_COLUMNS:
            raise ValueError("Unsupported booking sort field")
        if sort_direction not in BOOKING_SORT_DIRECTIONS:
            raise ValueError("Unsupported booking sort direction")

        try:
            with self._connection_factory() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                    require_permission(actor, Permission.VIEW_BOOKINGS, cursor=cursor)
                    rows = list_booking_rows(
                        cursor,
                        search=search.strip(),
                        status=status,
                        sort_by=sort_by,
                        sort_direction=sort_direction,
                    )
            return tuple(
                BookingSummary(
                    booking_id=int(row["bron_id"]),
                    guest_first_name=row["imya_gostya"],
                    guest_last_name=row["familiya_gostya"],
                    room_number=row["nomer_komnaty"],
                    check_in=row["data_zaezda"],
                    check_out=row["data_viezda"],
                    total_price=Decimal(row["itogovaya_cena"]),
                    status=row["status_broni"],
                    created_at=row["data_broni"],
                )
                for row in rows
            )
        except psycopg.Error as exc:
            raise BookingDataError("Bookings are temporarily unavailable") from exc

    def get_booking_details(
        self, *, actor: AuthenticatedUser, booking_id: int
    ) -> BookingDetails | None:
        if booking_id < 1:
            raise ValueError("Booking ID must be positive")
        try:
            with self._connection_factory() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                    require_permissions(
                        actor,
                        (
                            Permission.VIEW_BOOKINGS,
                            Permission.VIEW_GUEST_INFORMATION,
                            Permission.VIEW_PAYMENTS,
                        ),
                        cursor=cursor,
                    )
                    row = query_booking_details(cursor, booking_id)
                    if row is None:
                        return None
                    payment_rows = list_booking_payments(cursor, booking_id)
            payments = tuple(
                BookingPayment(
                    payment_id=int(payment["platezh_id"]),
                    payment_date=payment["data_platezha"],
                    amount=Decimal(payment["summa"]),
                    method=payment["sposob_oplaty"],
                    status=payment["status_platezha"],
                    transaction_number=payment["nomer_tranzakcii"],
                )
                for payment in payment_rows
            )
            return BookingDetails(
                booking_id=int(row["bron_id"]),
                created_at=row["data_broni"],
                guest_first_name=row["imya_gostya"],
                guest_last_name=row["familiya_gostya"],
                guest_phone=row["telefon_gostya"],
                guest_email=row["pochta_gostya"],
                room_number=row["nomer_komnaty"],
                room_category=row["kategoriya"],
                room_floor=row["etazh"],
                room_capacity=row["vmestimost"],
                room_nightly_rate=Decimal(row["cena_za_noch"]),
                check_in=row["data_zaezda"],
                check_out=row["data_viezda"],
                adults=int(row["vzroslye"]),
                children=int(row["deti"]),
                total_price=Decimal(row["itogovaya_cena"]),
                status=row["status_broni"],
                special_wishes=row["osobye_pozhelaniya"],
                payments=payments,
            )
        except psycopg.Error as exc:
            raise BookingDataError("Booking details are temporarily unavailable") from exc
