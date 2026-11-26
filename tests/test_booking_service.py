"""Mock-only tests for the Owner bookings read workflows."""

from __future__ import annotations

import unittest
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

import psycopg

from database.queries import list_booking_rows
from localization import tr
from services.booking_service import (
    BookingDataError,
    BookingDetails,
    BookingPayment,
    BookingService,
    BookingSummary,
)
from services.permissions import AuthorizationError
from tests.session_fixtures import issue_session
from ui.owner.bookings_page import OwnerBookingsPage


class BookingServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cursor = MagicMock()
        self.cursor.__enter__.return_value = self.cursor
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.connection.cursor.return_value = self.cursor
        self.connection_factory = MagicMock(return_value=self.connection)
        self.service = BookingService(self.connection_factory)
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.cursor.fetchone.return_value = ("owner", None, True, None, None, False, 0)

    @patch("services.booking_service.list_booking_rows")
    def test_loading_bookings_maps_database_rows(self, rows_query: MagicMock) -> None:
        rows_query.return_value = [
            {
                "bron_id": 37,
                "imya_gostya": "Алия",
                "familiya_gostya": "Садыкова",
                "nomer_komnaty": "304",
                "data_zaezda": date(2026, 12, 2),
                "data_viezda": date(2026, 12, 6),
                "itogovaya_cena": Decimal("42000.00"),
                "status_broni": "cancelled",
                "data_broni": date(2026, 11, 12),
            }
        ]

        rows = self.service.list_bookings(
            actor=self.owner,
            search="Алия",
            status="cancelled",
        )

        self.assertEqual(
            rows,
            (
                BookingSummary(
                    37,
                    "Алия",
                    "Садыкова",
                    "304",
                    date(2026, 12, 2),
                    date(2026, 12, 6),
                    Decimal("42000.00"),
                    "cancelled",
                    date(2026, 11, 12),
                ),
            ),
        )
        self.assertEqual(OwnerBookingsPage._status_label(rows[0].status), tr("status_cancelled"))
        rows_query.assert_called_once_with(
            self.cursor,
            search="Алия",
            status="cancelled",
            sort_by="created_at",
            sort_direction="desc",
        )

    @patch("services.booking_service.list_booking_rows", return_value=[])
    def test_empty_booking_list(self, rows_query: MagicMock) -> None:
        self.assertEqual(self.service.list_bookings(actor=self.owner), ())
        rows_query.assert_called_once()

    @patch("services.booking_service.list_booking_rows")
    def test_search_status_filter_and_sort_are_forwarded(self, rows_query: MagicMock) -> None:
        rows_query.return_value = []
        self.service.list_bookings(
            actor=self.owner,
            search="  30% room  ",
            status="reserved",
            sort_by="total_price",
            sort_direction="asc",
        )
        rows_query.assert_called_once_with(
            self.cursor,
            search="30% room",
            status="reserved",
            sort_by="total_price",
            sort_direction="asc",
        )

    def test_sort_field_is_strictly_allowlisted(self) -> None:
        with self.assertRaises(ValueError):
            self.service.list_bookings(
                actor=self.owner,
                sort_by="bron_id; DROP TABLE bookings",
            )
        self.connection_factory.assert_not_called()

    def test_admin_cannot_read_bookings_through_service(self) -> None:
        admin = issue_session(self, 3, "admin-user", "admin", 21)
        with patch("services.booking_service.list_booking_rows") as rows_query:
            with self.assertRaises(AuthorizationError):
                self.service.list_bookings(actor=admin)
        rows_query.assert_not_called()

    def test_employee_booking_access_rechecks_current_receptionist_status(self) -> None:
        receptionist = issue_session(self, 2, "desk-user", "employee", 17)
        self.cursor.fetchone.return_value = ("employee", 17, True, "Receptionist", "active", False, 0)
        with patch("services.booking_service.list_booking_rows", return_value=[]) as rows_query:
            self.assertEqual(self.service.list_bookings(actor=receptionist), ())
            self.cursor.fetchone.return_value = ("employee", 17, True, "Receptionist", "dismissed", False, 0)
            with self.assertRaises(AuthorizationError):
                self.service.list_bookings(actor=receptionist)
        rows_query.assert_called_once()

    def test_revoked_session_cannot_query_booking_details_or_payments(self) -> None:
        self.cursor.fetchone.return_value = None
        with (
            patch("services.booking_service.query_booking_details") as details,
            patch("services.booking_service.list_booking_payments") as payments,
        ):
            with self.assertRaises(AuthorizationError):
                self.service.get_booking_details(actor=self.owner, booking_id=37)
        details.assert_not_called()
        payments.assert_not_called()

    @patch("services.booking_service.list_booking_payments")
    @patch("services.booking_service.query_booking_details")
    def test_booking_details_and_related_payments(
        self, details_query: MagicMock, payments_query: MagicMock
    ) -> None:
        details_query.return_value = {
            "bron_id": 37,
            "data_broni": date(2026, 11, 12),
            "imya_gostya": "Алия",
            "familiya_gostya": "Садыкова",
            "telefon_gostya": "+7 777 123 45 67",
            "pochta_gostya": "guest@example.test",
            "nomer_komnaty": "304",
            "kategoriya": "Business",
            "etazh": 3,
            "vmestimost": 2,
            "cena_za_noch": Decimal("10000.00"),
            "data_zaezda": date(2026, 12, 2),
            "data_viezda": date(2026, 12, 6),
            "vzroslye": 2,
            "deti": 0,
            "itogovaya_cena": Decimal("42000.00"),
            "status_broni": "checked_in",
            "osobye_pozhelaniya": "Поздний заезд",
        }
        payments_query.return_value = [
            {
                "platezh_id": 81,
                "data_platezha": datetime(2026, 11, 20, 15, 45),
                "summa": Decimal("20000.00"),
                "sposob_oplaty": "card",
                "status_platezha": "paid",
                "nomer_tranzakcii": "TX-81",
            }
        ]

        booking = self.service.get_booking_details(actor=self.owner, booking_id=37)

        self.assertEqual(booking, BookingDetails(
            37,
            date(2026, 11, 12),
            "Алия",
            "Садыкова",
            "+7 777 123 45 67",
            "guest@example.test",
            "304",
            "Business",
            3,
            2,
            Decimal("10000.00"),
            date(2026, 12, 2),
            date(2026, 12, 6),
            2,
            0,
            Decimal("42000.00"),
            "checked_in",
            "Поздний заезд",
            (BookingPayment(
                81,
                datetime(2026, 11, 20, 15, 45),
                Decimal("20000.00"),
                "card",
                "paid",
                "TX-81",
            ),),
        ))
        details_query.assert_called_once_with(self.cursor, 37)
        payments_query.assert_called_once_with(self.cursor, 37)

    @patch("services.booking_service.list_booking_rows", side_effect=psycopg.OperationalError("offline"))
    def test_database_error_is_wrapped(self, rows_query: MagicMock) -> None:
        with self.assertRaises(BookingDataError):
            self.service.list_bookings(actor=self.owner)

    @patch("services.booking_service.list_booking_payments", side_effect=psycopg.OperationalError("offline"))
    @patch("services.booking_service.query_booking_details")
    def test_payment_query_error_is_wrapped(
        self, details_query: MagicMock, payments_query: MagicMock
    ) -> None:
        details_query.return_value = {
            "bron_id": 37,
            "data_broni": date(2026, 11, 12),
            "imya_gostya": "Алия",
            "familiya_gostya": "Садыкова",
            "telefon_gostya": None,
            "pochta_gostya": None,
            "nomer_komnaty": "304",
            "kategoriya": "Business",
            "etazh": 3,
            "vmestimost": 2,
            "cena_za_noch": Decimal("10000.00"),
            "data_zaezda": date(2026, 12, 2),
            "data_viezda": date(2026, 12, 6),
            "vzroslye": 2,
            "deti": 0,
            "itogovaya_cena": Decimal("42000.00"),
            "status_broni": "reserved",
            "osobye_pozhelaniya": None,
        }
        with self.assertRaises(BookingDataError):
            self.service.get_booking_details(actor=self.owner, booking_id=37)
        payments_query.assert_called_once_with(self.cursor, 37)


class BookingQueryTests(unittest.TestCase):
    def test_search_and_status_are_bound_as_parameters(self) -> None:
        cursor = MagicMock()
        cursor.fetchall.return_value = []

        list_booking_rows(
            cursor,
            search="x%' OR 1=1 --",
            status="cancelled",
            sort_by="check_in",
            sort_direction="asc",
        )

        sql, params = cursor.execute.call_args.args
        self.assertIn("booking_details_view", sql)
        self.assertIn("ORDER BY details.data_zaezda ASC", sql)
        self.assertNotIn("x%' OR 1=1 --", sql)
        self.assertEqual(
            params,
            ("%x%' OR 1=1 --%",) * 5 + ("cancelled",),
        )

    def test_arbitrary_sort_expression_is_rejected_before_execution(self) -> None:
        cursor = MagicMock()
        with self.assertRaises(ValueError):
            list_booking_rows(cursor, sort_by="bron_id; DROP TABLE bookings")
        cursor.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
