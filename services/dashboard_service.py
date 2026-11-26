"""Read-only Owner dashboard data service."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import psycopg

from database.connection import get_connection
from database.queries import get_owner_dashboard_metrics, get_recent_bookings
from services.auth_service import AuthenticatedUser
from services.permissions import Permission, require_permission


class DashboardDataError(Exception):
    """Raised when dashboard data cannot be loaded safely."""


@dataclass(frozen=True, slots=True)
class DashboardMetrics:
    total_rooms: int
    available_rooms: int
    occupied_rooms: int
    reserved_rooms: int
    active_bookings: int
    total_guests: int
    total_payments: int
    revenue_this_month: Decimal


@dataclass(frozen=True, slots=True)
class RecentBooking:
    booking_id: int
    guest_first_name: str | None
    guest_last_name: str | None
    room_number: str | None
    check_in: date | None
    check_out: date | None
    status: str | None


@dataclass(frozen=True, slots=True)
class OwnerDashboardData:
    metrics: DashboardMetrics
    recent_bookings: tuple[RecentBooking, ...]


class OwnerDashboardService:
    """Load dashboard statistics and recent bookings without writing data."""

    def __init__(self, connection_factory: Callable = get_connection) -> None:
        self._connection_factory = connection_factory

    def load(
        self, *, actor: AuthenticatedUser, booking_limit: int = 8
    ) -> OwnerDashboardData:
        if booking_limit < 1 or booking_limit > 100:
            raise ValueError("Booking limit must be between 1 and 100")
        try:
            with self._connection_factory() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                    require_permission(actor, Permission.VIEW_OWNER_DASHBOARD, cursor=cursor)
                    raw_metrics = get_owner_dashboard_metrics(cursor)
                    raw_bookings = get_recent_bookings(cursor, booking_limit)
            metrics = DashboardMetrics(
                total_rooms=int(raw_metrics["total_rooms"]),
                available_rooms=int(raw_metrics["available_rooms"]),
                occupied_rooms=int(raw_metrics["occupied_rooms"]),
                reserved_rooms=int(raw_metrics["reserved_rooms"]),
                active_bookings=int(raw_metrics["active_bookings"]),
                total_guests=int(raw_metrics["total_guests"]),
                total_payments=int(raw_metrics["total_payments"]),
                revenue_this_month=Decimal(raw_metrics["revenue_this_month"]),
            )
            bookings = tuple(
                RecentBooking(
                    booking_id=int(row["bron_id"]),
                    guest_first_name=row["imya_gostya"],
                    guest_last_name=row["familiya_gostya"],
                    room_number=row["nomer_komnaty"],
                    check_in=row["data_zaezda"],
                    check_out=row["data_viezda"],
                    status=row["status_broni"],
                )
                for row in raw_bookings
            )
            return OwnerDashboardData(metrics=metrics, recent_bookings=bookings)
        except psycopg.Error as exc:
            raise DashboardDataError("Dashboard data is temporarily unavailable") from exc
