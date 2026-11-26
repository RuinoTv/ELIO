"""Optional Owner read checks using issued-session fixtures and real PostgreSQL state."""

import os
import unittest
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import MagicMock

from database.connection import get_connection
from services.booking_service import BookingService
from services.owner_workspace_service import OwnerWorkspaceService
from tests.session_fixtures import issue_session
from database import queries
from services.owner_reports_service import OwnerReportsService


TARGET = "RRRT_reservation_service_test"


@unittest.skipUnless(os.getenv("ELIO_TEST_OWNER_READS") == "1", "requires disposable PostgreSQL")
class OwnerWorkspacePostgresTests(unittest.TestCase):
    def connect(self):
        if os.getenv("DB_NAME") != TARGET:
            raise RuntimeError("Owner read tests require the disposable database override")
        connection = get_connection()
        try:
            connection.autocommit = True
            connection.execute("SET default_transaction_read_only = on")
            if connection.execute("SELECT current_database()").fetchone() != (TARGET,):
                raise RuntimeError("Unexpected Owner test database")
            connection.autocommit = False
            return connection
        except BaseException:
            connection.close()
            raise

    def setUp(self):
        with self.connect() as connection:
            row = connection.execute(
                """SELECT user_id, username, session_version FROM public.elio_users
                   WHERE user_role='owner' AND is_active AND NOT must_change_password
                     AND employee_id IS NULL ORDER BY user_id LIMIT 1"""
            ).fetchone()
        self.assertIsNotNone(row, "Disposable database requires an existing active Owner")
        self.owner = issue_session(self, row[0], row[1], "owner", None, version=row[2])
        self.service = OwnerWorkspaceService(self.connect)

    def test_owner_reads_actual_rooms_status_filter_and_details(self):
        rooms, _ = self.service.list_rooms(actor=self.owner)
        with self.connect() as connection:
            count = connection.execute("SELECT count(*) FROM public.rooms").fetchone()[0]
            self.assertEqual(connection.execute("SHOW transaction_read_only").fetchone(), ("on",))
        self.assertEqual(len(rooms), min(30, count))
        filtered, _ = self.service.list_rooms(actor=self.owner, status="available")
        self.assertTrue(all(room.status == "available" for room in filtered))
        if rooms:
            details = self.service.get_details(actor=self.owner, room_id=rooms[0].room_id)
            self.assertEqual(details.room, rooms[0])

    def test_owner_reads_actual_payments_filters_and_associated_booking(self):
        payments, more = self.service.list_payments(actor=self.owner)
        with self.connect() as connection:
            count = connection.execute("SELECT count(*) FROM public.payments").fetchone()[0]
        self.assertEqual(len(payments), min(30, count))
        self.assertEqual(more, count > 30)
        filtered, _ = self.service.list_payments(actor=self.owner, status="paid")
        self.assertTrue(all(payment.status == "paid" for payment in filtered))
        if payments:
            details = BookingService(self.connect).get_booking_details(
                actor=self.owner, booking_id=payments[0].booking_id,
            )
            self.assertIsNotNone(details)
            self.assertIn(payments[0].payment_id, [payment.payment_id for payment in details.payments])

    def test_owner_report_matches_existing_data_without_writes(self):
        start, end = date(2026, 1, 1), date(2026, 12, 31)
        report = OwnerReportsService(self.connect).load(actor=self.owner, start=start, end=end)
        with self.connect() as connection:
            expected = connection.execute(
                """SELECT COALESCE(SUM(summa),0),COUNT(*) FROM payments WHERE status_platezha='paid'
                   AND data_platezha >= %s AND data_platezha < %s::date+1""", (start, end),
            ).fetchone()
            bookings = connection.execute(
                """SELECT komnata_id,data_zaezda,data_viezda,status_broni,data_broni FROM bookings"""
            ).fetchall()
            rooms = connection.execute("SELECT count(*) FROM rooms").fetchone()[0]
        self.assertEqual((report.gross_receipts, report.payment_count), expected)
        self.assertEqual(sum(method.amount for method in report.methods), report.gross_receipts)
        self.assertEqual(sum(method.count for method in report.methods), report.payment_count)
        nights = set()
        for room, arrival, departure, status, created in bookings:
            if status == "cancelled":
                continue
            day = max(start, arrival)
            while day < min(end + timedelta(days=1), departure):
                nights.add((room, day))
                day += timedelta(days=1)
        self.assertEqual(report.booked_room_nights, len(nights))
        self.assertEqual(report.inventory_room_nights, rooms * 365)
        self.assertEqual(report.bookings_created, sum(start <= row[4] <= end for row in bookings))
        self.assertEqual(report.scheduled_arrivals, sum(start <= row[1] <= end and row[3] != "cancelled" for row in bookings))
        self.assertEqual(report.scheduled_departures, sum(start <= row[2] <= end and row[3] != "cancelled" for row in bookings))
        self.assertEqual(sum(count for _, count in report.current_statuses), report.bookings_created)

    def test_report_aggregation_boundaries_and_overlaps_with_read_only_ctes(self):
        cursor = MagicMock()
        start, end = date(2026, 11, 10), date(2026, 11, 12)
        queries.get_owner_report_room_nights(cursor, start, end)
        sql, params = cursor.execute.call_args.args
        # VALUES supply transient input relations; no records or objects are created.
        fixture = """
        WITH fixture_bookings(komnata_id,data_zaezda,data_viezda,status_broni) AS (VALUES
          (1,DATE '2026-11-09',DATE '2026-11-12','reserved'),
          (1,DATE '2026-11-11',DATE '2026-11-13','checked_out'),
          (1,DATE '2026-11-13',DATE '2026-11-14','checked_in'),
          (1,DATE '2026-11-08',DATE '2026-11-10','checked_out'),
          (2,DATE '2026-11-10',DATE '2026-11-13','cancelled'),
          (2,DATE '2026-11-12',DATE '2026-11-14','reserved')),
        fixture_rooms(komnata_id) AS (VALUES (1),(2)),
        """
        sql = sql.replace("WITH merged AS", fixture + " merged AS")
        sql = sql.replace("public.bookings", "fixture_bookings").replace("public.rooms", "fixture_rooms")
        with self.connect() as connection:
            self.assertEqual(connection.execute(sql, params).fetchone(), (4, 6))
            fixture = """
            WITH fixture_payments(summa,status_platezha,data_platezha,sposob_oplaty) AS (VALUES
              (10::numeric,'paid',TIMESTAMP '2026-11-10 00:00:00','cash'),
              (20::numeric,'paid',TIMESTAMP '2026-11-12 23:59:59','card'),
              (500::numeric,'paid',TIMESTAMP '2026-11-13 00:00:00','cash'),
              (100::numeric,'refunded',TIMESTAMP '2026-11-11 12:00:00','cash'),
              (200::numeric,'pending',TIMESTAMP '2026-11-11 12:00:00','cash'))
            """
            queries.get_owner_report_payments(cursor, start, end)
            sql, params = cursor.execute.call_args.args
            self.assertEqual(connection.execute(
                fixture + sql.replace("public.payments", "fixture_payments"), params,
            ).fetchone(), (Decimal("30"), 2))
        empty = OwnerReportsService(self.connect).load(
            actor=self.owner, start=date(1900, 1, 1), end=date(1900, 1, 2),
        )
        self.assertTrue(empty.empty)
        self.assertEqual(empty.gross_receipts, 0)
        self.assertEqual(empty.booked_room_nights, 0)
