"""Authorized Reception guest reads and registration."""

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
import re

import psycopg

from database.connection import get_connection
from database.queries import get_guest_details, insert_guest, list_guest_bookings, list_guests
from services.permissions import Permission, require_permissions
from services.reception_service import require_reception_session
from services.sessions import AuthenticatedUser


PAGE_SIZE = 30
BOOKING_HISTORY_LIMIT = 20


class GuestError(Exception):
    """Contains a localization key safe to present to the user."""


@dataclass(frozen=True, slots=True)
class GuestSummary:
    guest_id: int
    first_name: str
    last_name: str
    phone: str
    email: str
    registered_on: date

    @property
    def full_name(self) -> str:
        return f"{self.last_name} {self.first_name}"


@dataclass(frozen=True, slots=True)
class GuestBooking:
    booking_id: int
    room_number: str
    arrival: date
    departure: date
    status: str


@dataclass(frozen=True, slots=True)
class GuestDetails:
    summary: GuestSummary
    birth_date: date
    citizenship: str
    city: str
    bookings: tuple[GuestBooking, ...]


@dataclass(frozen=True, slots=True)
class GuestRegistration:
    first_name: str
    last_name: str
    birth_date: date
    phone: str
    email: str
    document_number: str = field(repr=False)
    citizenship: str
    city: str

    def validated_fields(self) -> dict:
        limits = {
            "first_name": 60, "last_name": 60, "phone": 20, "email": 120,
            "document_number": 40, "citizenship": 60, "city": 80,
        }
        values = {name: getattr(self, name).strip() for name in limits}
        if any(not value for value in values.values()):
            raise GuestError("guest_error_required")
        if any(len(value) > limits[name] or "\x00" in value for name, value in values.items()):
            raise GuestError("guest_error_length")
        phone = re.sub(r"[ ()-]", "", values["phone"])
        if not re.fullmatch(r"\+77[0-9]{9}", phone):
            raise GuestError("guest_error_phone")
        values["phone"] = f"{phone[:2]} {phone[2:5]} {phone[5:8]} {phone[8:10]} {phone[10:]}"
        if not re.fullmatch(r"[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+", values["email"]):
            raise GuestError("guest_error_email")
        if type(self.birth_date) is not date:
            raise GuestError("guest_error_birth_date")
        return dict(values, birth_date=self.birth_date)


_CONSTRAINT_ERRORS = {
    "guests_telefon_key": "guest_error_duplicate_phone",
    "guests_pochta_key": "guest_error_duplicate_email",
    "guests_nomer_dokumenta_key": "guest_error_duplicate_document",
    "chk_guest_adult_at_registration": "guest_error_birth_date",
    "chk_guest_phone": "guest_error_phone",
}


def guest_constraint_error_key(error: psycopg.IntegrityError) -> str | None:
    return _CONSTRAINT_ERRORS.get(error.diag.constraint_name)


class GuestService:
    def __init__(self, connection_factory: Callable = get_connection) -> None:
        self._connection_factory = connection_factory

    @contextmanager
    def _authorized_cursor(self, actor: AuthenticatedUser, *permissions: Permission, write=False):
        require_reception_session(actor, permissions[0])
        try:
            with self._connection_factory() as connection, connection.cursor() as cursor:
                if not write:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                require_permissions(actor, permissions, cursor=cursor, lock_account=write)
                yield cursor
        except psycopg.IntegrityError as error:
            # PostgreSQL diagnostics can include personal data. Expose only a message key.
            key = guest_constraint_error_key(error) or "guest_error_save"
            raise GuestError(key) from None
        except psycopg.Error:
            raise GuestError("guest_error_save" if write else "guest_error_load") from None

    def list_guests(self, *, actor: AuthenticatedUser, search="", after_id=None):
        with self._authorized_cursor(actor, Permission.VIEW_GUEST_INFORMATION) as cursor:
            rows = list_guests(cursor, search=" ".join(search.split())[:120],
                              after_id=after_id, limit=PAGE_SIZE + 1)
        return tuple(GuestSummary(*row) for row in rows[:PAGE_SIZE]), len(rows) > PAGE_SIZE

    def get_details(self, *, actor: AuthenticatedUser, guest_id: int) -> GuestDetails | None:
        with self._authorized_cursor(actor, Permission.VIEW_GUEST_INFORMATION,
                                     Permission.VIEW_BOOKINGS) as cursor:
            row = get_guest_details(cursor, guest_id)
            if row is None:
                return None
            bookings = list_guest_bookings(cursor, guest_id, limit=BOOKING_HISTORY_LIMIT)
        return GuestDetails(GuestSummary(*row[:6]), *row[6:],
                            tuple(GuestBooking(*booking) for booking in bookings))

    def register(self, *, actor: AuthenticatedUser, guest: GuestRegistration) -> int:
        with self._authorized_cursor(actor, Permission.REGISTER_GUESTS, write=True) as cursor:
            return insert_guest(cursor, **guest.validated_fields())
