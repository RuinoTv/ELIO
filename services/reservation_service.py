"""Reception availability, draft validation, and atomic reservation confirmation."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal

import psycopg

from database.connection import get_connection
from database.queries import (
    get_guest_details,
    get_reservation_room,
    insert_guest,
    insert_reservation,
    insert_reservation_occupant,
    insert_reservation_preferences,
    list_reservation_rooms,
    lock_employee_for_account,
    lock_reservation_schema,
    reservation_calendar_inventory,
    reservation_guest_checks,
    reservation_room_has_overlap,
    reservation_stay_date,
)
from services.guest_service import GuestError, GuestRegistration, guest_constraint_error_key
from services.permissions import Permission, require_permissions
from services.reception_service import require_reception_session
from services.room_service import ROOM_CATEGORIES, RoomSummary
from services.sessions import AuthenticatedUser


MAX_PARTY_SIZE = 5  # rooms.vmestimost
BOOKING_TOTAL_LIMIT = Decimal("10000000000")  # upper bound for numeric(12, 2)


class ReservationError(Exception):
    """A safe error code that the caller can present without discarding its draft."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class ReservationValidationError(ReservationError):
    pass


class RoomUnavailableError(ReservationError):
    def __init__(self) -> None:
        super().__init__("room_unavailable")


class QuoteReviewRequired(ReservationError):
    def __init__(self, current_quote: ReservationQuote) -> None:
        self.current_quote = current_quote
        super().__init__("quote_review_required")


class ReservationDataError(ReservationError):
    pass


@dataclass(frozen=True, slots=True)
class ReservationStay:
    check_in: date
    check_out: date
    category: str
    adults: int
    children: int
    child_ages: tuple[int, ...] = ()

    @property
    def party_size(self) -> int:
        return self.adults + self.children


@dataclass(frozen=True, slots=True)
class ReservationQuote:
    stay: ReservationStay
    room_id: int
    nights: int
    nightly_rate: Decimal
    total: Decimal


@dataclass(frozen=True, slots=True)
class AvailableRoom:
    room: RoomSummary
    quote: ReservationQuote


@dataclass(frozen=True, slots=True)
class CalendarAvailability:
    today: date
    maximum_capacity: int
    nights: dict[date, frozenset[int]]


@dataclass(frozen=True, slots=True)
class AdditionalOccupant:
    position: int
    kind: str
    first_name: str
    last_name: str
    birth_date: date | None = None
    age_at_arrival: int | None = None


@dataclass(frozen=True, slots=True)
class ReservationPreferences:
    bed_preference: str | None = None
    sleeping_arrangement: str | None = None
    child_separate_sleeping_place: bool | None = None
    requested_services: str | None = None


@dataclass(frozen=True, slots=True)
class ReservationDraft:
    stay: ReservationStay
    room_id: int
    guest_id: int | None = None
    new_guest: GuestRegistration | None = field(default=None, repr=False)
    occupants: tuple[AdditionalOccupant, ...] = ()
    preferences: ReservationPreferences = ReservationPreferences()
    special_requests: str | None = None


@dataclass(frozen=True, slots=True)
class ReservationConfirmation:
    booking_id: int
    guest_id: int
    quote: ReservationQuote


def _validate_stay(stay: ReservationStay, today: date) -> None:
    if type(stay.check_in) is not date or stay.check_in < today:
        raise ReservationValidationError("invalid_check_in")
    if type(stay.check_out) is not date or stay.check_out <= stay.check_in:
        raise ReservationValidationError("invalid_check_out")
    if stay.category not in ROOM_CATEGORIES:
        raise ReservationValidationError("invalid_category")
    if (type(stay.adults) is not int or stay.adults < 1 or type(stay.children) is not int
            or stay.children < 0 or stay.party_size > MAX_PARTY_SIZE):
        raise ReservationValidationError("invalid_party_size")
    if (not isinstance(stay.child_ages, tuple) or len(stay.child_ages) != stay.children
            or any(type(age) is not int or not 0 <= age <= 17 for age in stay.child_ages)):
        raise ReservationValidationError("invalid_child_ages")


_ARRIVAL_TODAY = ("available",)
_FUTURE_ARRIVAL = ("available", "reserved")


def _room_statuses(stay: ReservationStay, today: date) -> tuple[str, ...]:
    # Future reservations may use a currently reserved room if dates are free.
    # Cleaning/occupation have no verified readiness date, so hold them.
    return _ARRIVAL_TODAY if stay.check_in == today else _FUTURE_ARRIVAL


def calendar_range_available(nights: dict[date, frozenset[int]], start: date, end: date) -> bool:
    """A single room must be free every night. Departure day is excluded."""
    if end <= start:
        return False
    common = nights.get(start, frozenset())
    for offset in range(1, (end - start).days):
        if not common:
            return False
        common = common & nights.get(start + timedelta(days=offset), frozenset())
    return bool(common)


def _quote(stay: ReservationStay, room: RoomSummary) -> ReservationQuote:
    nights = (stay.check_out - stay.check_in).days
    return ReservationQuote(stay, room.room_id, nights, room.nightly_rate, room.nightly_rate * nights)


def _positive_id(value: int | None) -> bool:
    return type(value) is int and 1 <= value <= 2_147_483_647


def _text(value: str | None, code: str, limit: int | None = None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or "\x00" in value:
        raise ReservationValidationError(code)
    value = value.strip()
    if limit is not None and len(value) > limit:
        raise ReservationValidationError(code)
    return value or None


def _occupants(draft: ReservationDraft) -> tuple[AdditionalOccupant, ...]:
    normalized = []
    child_ages = []
    adults = 1
    for occupant in draft.occupants:
        first = _text(occupant.first_name, "invalid_occupant_name", 60)
        last = _text(occupant.last_name, "invalid_occupant_name", 60)
        if not first or not last:
            raise ReservationValidationError("invalid_occupant_name")
        if type(occupant.position) is not int or occupant.position < 1:
            raise ReservationValidationError("invalid_occupant_positions")
        if occupant.kind == "adult":
            dob = occupant.birth_date
            arrival = draft.stay.check_in
            if (type(dob) is not date or occupant.age_at_arrival is not None
                    or (dob.year + 18, dob.month, dob.day) > (arrival.year, arrival.month, arrival.day)):
                raise ReservationValidationError("invalid_adult_birth_date")
            adults += 1
        elif occupant.kind == "child":
            age = occupant.age_at_arrival
            if occupant.birth_date is not None or type(age) is not int or not 0 <= age <= 17:
                raise ReservationValidationError("invalid_child_ages")
            child_ages.append(age)
        else:
            raise ReservationValidationError("invalid_occupant_kind")
        normalized.append(replace(occupant, first_name=first, last_name=last))
    if sorted(o.position for o in normalized) != list(range(1, len(normalized) + 1)):
        raise ReservationValidationError("invalid_occupant_positions")
    if adults != draft.stay.adults or len(child_ages) != draft.stay.children:
        raise ReservationValidationError("occupant_count_mismatch")
    if sorted(child_ages) != sorted(draft.stay.child_ages):
        raise ReservationValidationError("occupant_age_mismatch")
    return tuple(sorted(normalized, key=lambda occupant: occupant.position))


def _preferences(requests: ReservationPreferences) -> ReservationPreferences:
    if requests.bed_preference not in (None, "single", "double", "twin"):
        raise ReservationValidationError("invalid_bed_preference")
    separate = requests.child_separate_sleeping_place
    if separate is not None and type(separate) is not bool:
        raise ReservationValidationError("invalid_child_sleeping_preference")
    return replace(
        requests,
        sleeping_arrangement=_text(requests.sleeping_arrangement, "invalid_sleeping_arrangement", 1000),
        requested_services=_text(requests.requested_services, "invalid_requested_services", 1000),
    )


class ReservationService:
    def __init__(self, connection_factory: Callable = get_connection) -> None:
        self._connect = connection_factory

    @contextmanager
    def _authorized(self, actor: AuthenticatedUser, *, write=False, guest=False, register=False):
        permission = Permission.CREATE_BOOKINGS if write or guest else Permission.VIEW_ROOMS
        require_reception_session(actor, permission)
        permissions = (permission, Permission.VIEW_BOOKINGS)
        if guest:
            permissions += (Permission.VIEW_ROOMS, Permission.VIEW_GUEST_INFORMATION)
        if register:
            permissions += (Permission.REGISTER_GUESTS,)
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                if write:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
                    # Follow the employee-then-account lock order of password changes.
                    if actor.employee_id is not None:
                        lock_employee_for_account(cursor, actor.employee_id, shared=True)
                else:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                require_permissions(actor, permissions, cursor=cursor, lock_account=write)
                yield cursor
        except psycopg.Error as error:
            if error.sqlstate == "23P01":
                raise RoomUnavailableError() from None
            if isinstance(error, psycopg.IntegrityError):
                key = guest_constraint_error_key(error)
                if key is not None:
                    raise ReservationValidationError(key) from None
            if isinstance(error, psycopg.errors.UndefinedTable):
                raise ReservationDataError("reservation_schema_unavailable") from None
            raise ReservationDataError("reservation_save_failed" if write else "reservation_read_failed") from None

    def calendar_availability(
        self, *, actor: AuthenticatedUser, category: str, party_size: int, start: date, end: date,
    ) -> CalendarAvailability:
        if category not in ROOM_CATEGORIES:
            raise ReservationValidationError("invalid_category")
        if type(party_size) is not int or not 1 <= party_size <= MAX_PARTY_SIZE:
            raise ReservationValidationError("invalid_party_size")
        if type(start) is not date or type(end) is not date or not 1 <= (end - start).days <= 42:
            raise ReservationValidationError("invalid_check_out")
        with self._authorized(actor) as cursor:
            today = reservation_stay_date(cursor)
            inventory = reservation_calendar_inventory(
                cursor, category=category, statuses=_FUTURE_ARRIVAL, start=start, end=end,
            )
        nights = {}
        for offset in range((end - start).days):
            night = start + timedelta(days=offset)
            if night < today:
                continue
            statuses = _ARRIVAL_TODAY if night == today else _FUTURE_ARRIVAL
            eligible = {room_id for room_id, capacity, status, _, _ in inventory
                        if capacity >= party_size and status in statuses}
            blocked = {room_id for room_id, _, _, arrival, departure in inventory
                       if arrival is not None and arrival <= night < departure}
            nights[night] = frozenset(eligible - blocked)
        return CalendarAvailability(today, max((row[1] for row in inventory), default=0), nights)

    def search_rooms(self, *, actor: AuthenticatedUser, stay: ReservationStay) -> tuple[AvailableRoom, ...]:
        with self._authorized(actor) as cursor:
            today = reservation_stay_date(cursor)
            _validate_stay(stay, today)
            rows = list_reservation_rooms(
                cursor, category=stay.category, party_size=stay.party_size,
                statuses=_room_statuses(stay, today), check_in=stay.check_in, check_out=stay.check_out,
            )
            rooms = (RoomSummary(*row) for row in rows)
            return tuple(
                AvailableRoom(room, quote) for room in rooms
                if (quote := _quote(stay, room)).total < BOOKING_TOTAL_LIMIT
            )

    def _current_quote(self, cursor, stay: ReservationStay, room_id: int, *, lock: bool) -> ReservationQuote:
        today = reservation_stay_date(cursor)
        _validate_stay(stay, today)
        if not _positive_id(room_id):
            raise ReservationValidationError("invalid_room_id")
        row = get_reservation_room(cursor, room_id, lock=lock)
        if row is None:
            raise RoomUnavailableError()
        room = RoomSummary(*row)
        if room.category != stay.category or room.status not in _room_statuses(stay, today):
            raise RoomUnavailableError()
        if stay.party_size > room.capacity:
            raise ReservationValidationError("room_capacity_exceeded")
        if reservation_room_has_overlap(
            cursor, room_id=room_id, check_in=stay.check_in, check_out=stay.check_out,
        ):
            raise RoomUnavailableError()
        quote = _quote(stay, room)
        if quote.total >= BOOKING_TOTAL_LIMIT:
            raise ReservationValidationError("reservation_total_out_of_range")
        return quote

    def calculate_quote(self, *, actor: AuthenticatedUser, stay: ReservationStay, room_id: int) -> ReservationQuote:
        with self._authorized(actor) as cursor:
            return self._current_quote(cursor, stay, room_id, lock=False)

    def _guest_fields(self, cursor, draft: ReservationDraft) -> dict | None:
        if draft.new_guest is None:
            if not _positive_id(draft.guest_id):
                raise ReservationValidationError("invalid_guest_selection")
            if get_guest_details(cursor, draft.guest_id) is None:
                raise ReservationValidationError("guest_not_found")
            return None
        if draft.guest_id is not None:
            raise ReservationValidationError("invalid_guest_selection")
        try:
            values = draft.new_guest.validated_fields()
        except GuestError as error:
            raise ReservationValidationError(str(error)) from None
        adult, duplicate_phone, duplicate_email, duplicate_document = reservation_guest_checks(
            cursor, birth_date=values["birth_date"], phone=values["phone"], email=values["email"],
            document_number=values["document_number"],
        )
        for invalid, code in (
            (not adult, "guest_error_birth_date"),
            (duplicate_phone, "guest_error_duplicate_phone"),
            (duplicate_email, "guest_error_duplicate_email"),
            (duplicate_document, "guest_error_duplicate_document"),
        ):
            if invalid:
                raise ReservationValidationError(code)
        return values

    def validate_draft(self, *, actor: AuthenticatedUser, draft: ReservationDraft) -> ReservationQuote:
        """Validate the whole draft using read-only queries and return the quote for review."""
        with self._authorized(actor, guest=True, register=draft.new_guest is not None) as cursor:
            quote = self._current_quote(cursor, draft.stay, draft.room_id, lock=False)
            _occupants(draft)
            _preferences(draft.preferences)
            _text(draft.special_requests, "invalid_special_requests")
            self._guest_fields(cursor, draft)
            return quote

    def confirm(
        self, *, actor: AuthenticatedUser, draft: ReservationDraft, reviewed_quote: ReservationQuote,
    ) -> ReservationConfirmation:
        with self._authorized(actor, write=True, guest=True, register=draft.new_guest is not None) as cursor:
            if not lock_reservation_schema(cursor):
                raise ReservationDataError("reservation_schema_unavailable")
            quote = self._current_quote(cursor, draft.stay, draft.room_id, lock=True)
            if type(reviewed_quote) is not ReservationQuote or reviewed_quote != quote:
                raise QuoteReviewRequired(quote)
            occupants = _occupants(draft)
            requests = asdict(_preferences(draft.preferences))
            special_requests = _text(draft.special_requests, "invalid_special_requests")
            guest_fields = self._guest_fields(cursor, draft)
            require_reception_session(actor, Permission.CREATE_BOOKINGS)
            guest_id = draft.guest_id if guest_fields is None else insert_guest(cursor, **guest_fields)
            booking_id = insert_reservation(
                cursor, guest_id=guest_id, room_id=draft.room_id, check_in=draft.stay.check_in,
                check_out=draft.stay.check_out, adults=draft.stay.adults, children=draft.stay.children,
                total=quote.total, special_requests=special_requests,
            )
            for occupant in occupants:
                insert_reservation_occupant(cursor, booking_id, **asdict(occupant))
            if any(value is not None for value in requests.values()):
                insert_reservation_preferences(cursor, booking_id, **requests)
            return ReservationConfirmation(booking_id, guest_id, quote)
