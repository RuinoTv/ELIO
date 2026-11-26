"""Read-only Owner reports with explicit gross-receipt and scheduled-stay semantics."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import psycopg

from database.connection import get_connection
from database.queries import (
    get_owner_report_bookings, get_owner_report_methods, get_owner_report_payments,
    get_owner_report_room_nights, get_owner_report_statuses,
)
from services.permissions import AuthorizationError, Permission, has_permission, require_permissions


class ReportError(Exception):
    """Safe localization key for invalid report input or unavailable data."""


@dataclass(frozen=True, slots=True)
class PaymentMethodTotal:
    method: str
    count: int
    amount: Decimal


@dataclass(frozen=True, slots=True)
class OwnerReport:
    start: date
    end: date
    gross_receipts: Decimal
    payment_count: int
    methods: tuple[PaymentMethodTotal, ...]
    bookings_created: int
    scheduled_arrivals: int
    scheduled_departures: int
    current_statuses: tuple[tuple[str, int], ...]
    booked_room_nights: int
    inventory_room_nights: int

    @property
    def booking_utilization(self) -> Decimal | None:
        if self.inventory_room_nights == 0:
            return None
        return Decimal(self.booked_room_nights) * 100 / Decimal(self.inventory_room_nights)

    @property
    def empty(self) -> bool:
        return not any((self.payment_count, self.bookings_created, self.scheduled_arrivals,
                        self.scheduled_departures, self.booked_room_nights))


class OwnerReportsService:
    def __init__(self, connection_factory=get_connection):
        self._connect = connection_factory

    def load(self, *, actor, start: date, end: date) -> OwnerReport:
        if not has_permission(actor, Permission.VIEW_OWNER_DASHBOARD) or actor.user_role != "owner":
            raise AuthorizationError("Owner report access denied")
        if type(start) is not date or type(end) is not date or start > end:
            raise ReportError("reports_invalid_dates")
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                require_permissions(actor, (
                    Permission.VIEW_OWNER_DASHBOARD, Permission.VIEW_PAYMENTS,
                    Permission.VIEW_BOOKINGS, Permission.VIEW_ROOMS,
                ), cursor=cursor)
                total, count = get_owner_report_payments(cursor, start, end)
                methods = get_owner_report_methods(cursor, start, end)
                created, arrivals, departures = get_owner_report_bookings(cursor, start, end)
                statuses = get_owner_report_statuses(cursor, start, end)
                nights, capacity = get_owner_report_room_nights(cursor, start, end)
            return OwnerReport(
                start, end, Decimal(total), count,
                tuple(PaymentMethodTotal(method, number, Decimal(amount)) for method, number, amount in methods),
                created, arrivals, departures, tuple(statuses), int(nights), int(capacity),
            )
        except psycopg.Error:
            raise ReportError("reports_load_error") from None
