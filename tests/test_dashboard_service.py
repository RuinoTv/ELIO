"""Mock-only tests for Owner dashboard data retrieval."""

from __future__ import annotations

import unittest
from decimal import Decimal
from unittest.mock import MagicMock, patch

import psycopg

from services.dashboard_service import (
    DashboardDataError,
    DashboardMetrics,
    OwnerDashboardService,
    RecentBooking,
)
from services.permissions import AuthorizationError
from tests.session_fixtures import issue_session


class OwnerDashboardServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cursor = MagicMock()
        self.cursor.__enter__.return_value = self.cursor
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.connection.cursor.return_value = self.cursor
        self.connection_factory = MagicMock(return_value=self.connection)
        self.service = OwnerDashboardService(self.connection_factory)
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.cursor.fetchone.return_value = ("owner", None, True, None, None, False, 0)

    @patch("services.dashboard_service.get_recent_bookings")
    @patch("services.dashboard_service.get_owner_dashboard_metrics")
    def test_loads_dashboard_metrics_and_recent_bookings(
        self, metrics_query: MagicMock, bookings_query: MagicMock
    ) -> None:
        metrics_query.return_value = {
            "total_rooms": 14,
            "available_rooms": 1,
            "occupied_rooms": 5,
            "reserved_rooms": 7,
            "active_bookings": 15,
            "total_guests": 42,
            "total_payments": 32,
            "revenue_this_month": Decimal("125000.50"),
        }
        bookings_query.return_value = [
            {
                "bron_id": 1001,
                "imya_gostya": "Алия",
                "familiya_gostya": "Садыкова",
                "nomer_komnaty": "304",
                "data_zaezda": None,
                "data_viezda": None,
                "status_broni": "reserved",
            }
        ]

        data = self.service.load(actor=self.owner, booking_limit=5)

        self.assertEqual(
            data.metrics,
            DashboardMetrics(14, 1, 5, 7, 15, 42, 32, Decimal("125000.50")),
        )
        self.assertEqual(
            data.recent_bookings,
            (RecentBooking(1001, "Алия", "Садыкова", "304", None, None, "reserved"),),
        )
        metrics_query.assert_called_once_with(self.cursor)
        bookings_query.assert_called_once_with(self.cursor, 5)

    @patch("services.dashboard_service.get_recent_bookings", return_value=[])
    @patch("services.dashboard_service.get_owner_dashboard_metrics")
    def test_empty_recent_bookings_return_empty_tuple(
        self, metrics_query: MagicMock, bookings_query: MagicMock
    ) -> None:
        metrics_query.return_value = {
            "total_rooms": 0,
            "available_rooms": 0,
            "occupied_rooms": 0,
            "reserved_rooms": 0,
            "active_bookings": 0,
            "total_guests": 0,
            "total_payments": 0,
            "revenue_this_month": Decimal("0"),
        }

        data = self.service.load(actor=self.owner)

        self.assertEqual(data.recent_bookings, ())
        bookings_query.assert_called_once_with(self.cursor, 8)

    @patch(
        "services.dashboard_service.get_owner_dashboard_metrics",
        side_effect=psycopg.OperationalError("database unavailable"),
    )
    def test_database_error_is_wrapped(self, metrics_query: MagicMock) -> None:
        with self.assertRaises(DashboardDataError):
            self.service.load(actor=self.owner)
        metrics_query.assert_called_once_with(self.cursor)

    def test_booking_limit_is_validated(self) -> None:
        with self.assertRaises(ValueError):
            self.service.load(actor=self.owner, booking_limit=0)
        self.connection_factory.assert_not_called()

    def test_reception_employee_cannot_load_owner_dashboard_data(self) -> None:
        receptionist = issue_session(self, 2, "desk-user", "employee", 17)
        with patch("services.dashboard_service.get_owner_dashboard_metrics") as metrics:
            with self.assertRaises(AuthorizationError):
                self.service.load(actor=receptionist)
        metrics.assert_not_called()


if __name__ == "__main__":
    unittest.main()
