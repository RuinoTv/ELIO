"""Compact hotel-date Reception overview using authorized read-only queries."""

from dataclasses import dataclass
from datetime import date

import psycopg

from database.connection import get_connection
from database.queries import get_reception_overview, list_reception_upcoming
from services.permissions import Permission, require_permissions
from services.reception_service import require_reception_session


class ReceptionDashboardError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class UpcomingReservation:
    booking_id: int
    first_name: str
    last_name: str
    room_number: str
    arrival: date
    departure: date


@dataclass(frozen=True, slots=True)
class ReceptionOverview:
    hotel_date: date
    arrivals: int
    departures: int
    occupied: int
    available: int
    upcoming: int
    reservations: tuple[UpcomingReservation, ...]


class ReceptionDashboardService:
    def __init__(self, connection_factory=get_connection):
        self._connect = connection_factory

    def load(self, *, actor) -> ReceptionOverview:
        require_reception_session(actor, Permission.VIEW_BOOKINGS)
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                require_permissions(
                    actor, (Permission.VIEW_BOOKINGS, Permission.VIEW_ROOMS, Permission.VIEW_GUEST_INFORMATION),
                    cursor=cursor,
                )
                metrics = get_reception_overview(cursor)
                rows = list_reception_upcoming(cursor)
            return ReceptionOverview(*metrics, tuple(UpcomingReservation(*row) for row in rows))
        except psycopg.Error:
            raise ReceptionDashboardError("reception_overview_error") from None
