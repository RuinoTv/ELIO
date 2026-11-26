"""Opt in with ELIO_TEST_RESERVATIONS=1 on the dedicated disposable database."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
import os
from threading import Barrier
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg

from database.connection import get_connection
from database.queries import insert_guest, insert_reservation
from services import reservation_service as reservations
from services import booking_service as bookings
from services import payment_service
from services.payment_service import PaymentError, PaymentService
from services.room_service import CleaningError, RoomService
from services.reception_dashboard_service import ReceptionDashboardService
from services.auth_service import AuthService
from services.guest_service import GuestError, GuestRegistration, GuestService
from services.permissions import AuthorizationError


TEST_DATABASE = "RRRT_reservation_service_test"


@unittest.skipUnless(os.getenv("ELIO_TEST_RESERVATIONS") == "1", "requires disposable PostgreSQL")
class PostgresReservationTests(unittest.TestCase):
    def setUp(self):
        # Fail before connecting: opting in must never probe the normal application database.
        if os.getenv("DB_NAME") != TEST_DATABASE:
            raise RuntimeError("Reservation tests require the disposable database override")
        with get_connection() as configured:
            configured.execute("SET TRANSACTION READ ONLY")
            if configured.execute("SELECT current_database()").fetchone() != (TEST_DATABASE,):
                raise RuntimeError("Unexpected reservation test database")
            self.parameters = configured.info.get_parameters() | {"password": configured.info.password}
        self.tag = uuid4().hex
        self.room_ids = []
        self.guest_id = self.employee_id = None
        self.addCleanup(self.clean_fixtures)
        self.service = reservations.ReservationService(self.connect)
        self.auth = AuthService(self.connect)
        password = uuid4().hex
        self.password = password
        with self.connect() as connection, connection.cursor() as cursor:
            today = cursor.execute("SELECT CURRENT_DATE").fetchone()[0]
            self.stay = reservations.ReservationStay(today, today + timedelta(days=2), "Economy", 1, 0)
            self.guest = self.guest_registration()
            self.guest_id = insert_guest(cursor, **self.guest.validated_fields())
            self.employee_id = cursor.execute(
                """
                INSERT INTO employees (imya, familiya, data_rozhdeniya, telefon, pochta, dolzhnost,
                                       data_priema, zarplata, chasov_v_nedelyu, uroven_dostupa)
                VALUES ('Synthetic', 'Reception', '1990-01-01', %s, %s, 'Receptionist',
                        CURRENT_DATE, 1, 40, 1)
                RETURNING sotrudnik_id
                """,
                (self.guest.phone, self.guest.email),
            ).fetchone()[0]
            cursor.execute(
                """
                INSERT INTO elio_users (employee_id, username, password_hash, user_role, is_active)
                VALUES (%s, %s, %s, 'employee', true)
                """,
                (self.employee_id, self.tag, self.auth.hash_password(password)),
            )
        self.actor = self.auth.authenticate(self.tag, password)
        self.addCleanup(self.auth.logout, self.actor)

    def connect(self):
        connection = psycopg.connect(**(self.parameters | {"dbname": TEST_DATABASE}), autocommit=True)
        try:
            if connection.execute("SELECT current_database()").fetchone() != (TEST_DATABASE,):
                raise RuntimeError("Reservation tests require the dedicated disposable database")
            connection.execute("SET statement_timeout = '15s'")
            connection.autocommit = False
            return connection
        except BaseException:
            connection.close()
            raise

    def guest_registration(self):
        tag = uuid4().hex
        number = int(tag[:12], 16) % 10000000
        return GuestRegistration(
            "Synthetic", "Reservation", date(1990, 1, 1),
            f"+7 799 {number // 10000:03d} {number // 100 % 100:02d} {number % 100:02d}",
            f"{self.tag}-{tag[:12]}@example.test", tag, "Test", "Test",
        )

    def room(self, status="available", capacity=5, category="Economy"):
        with self.connect() as connection:
            room_id = connection.execute(
                """
                INSERT INTO rooms (nomer_komnaty, etazh, kategoriya, vmestimost, cena_za_noch,
                                   status, trebuemyi_uroven_dostupa)
                VALUES (%s, 1, %s, %s, 32.15, %s, 1) RETURNING komnata_id
                """,
                (uuid4().hex[:10], category, capacity, status),
            ).fetchone()[0]
        self.room_ids.append(room_id)
        return room_id

    def clean_fixtures(self):
        with self.connect() as connection:
            connection.execute("DELETE FROM room_cleaning WHERE komnata_id = ANY(%s)", (self.room_ids,))
            connection.execute(
                "DELETE FROM payments WHERE bron_id IN (SELECT bron_id FROM bookings WHERE komnata_id = ANY(%s))",
                (self.room_ids,),
            )
            for table in ("booking_occupants", "booking_preferences"):
                connection.execute(
                    f"DELETE FROM {table} WHERE bron_id IN (SELECT bron_id FROM bookings "
                    "WHERE komnata_id = ANY(%s))",
                    (self.room_ids,),
                )
            connection.execute("DELETE FROM bookings WHERE komnata_id = ANY(%s)", (self.room_ids,))
            connection.execute("DELETE FROM rooms WHERE komnata_id = ANY(%s)", (self.room_ids,))
            connection.execute("DELETE FROM guests WHERE pochta LIKE %s", (f"{self.tag}-%@example.test",))
            if self.employee_id is not None:
                connection.execute("DELETE FROM elio_users WHERE employee_id = %s", (self.employee_id,))
                connection.execute("DELETE FROM employees WHERE sotrudnik_id = %s", (self.employee_id,))

    def search(self, stay=None):
        return {entry.room.room_id for entry in self.service.search_rooms(actor=self.actor, stay=stay or self.stay)}

    def book_fixture(self, room, status):
        with self.connect() as connection, connection.cursor() as cursor:
            booking_id = insert_reservation(
                cursor, guest_id=self.guest_id, room_id=room, check_in=self.stay.check_in,
                check_out=self.stay.check_out, adults=1, children=0, total=Decimal("64.30"),
                special_requests=None,
            )
            cursor.execute("UPDATE bookings SET status_broni = %s WHERE bron_id = %s", (status, booking_id))

    def test_availability_uses_both_dated_bookings_and_operational_status(self):
        rooms = {status: self.room(status) for status in ("available", "reserved", "maintenance", "occupied", "cleaning")}
        self.assertEqual(self.search() & set(rooms.values()), {rooms["available"]})
        future = replace(self.stay, check_in=self.stay.check_out,
                         check_out=self.stay.check_out + timedelta(days=2))
        self.assertEqual(self.search(future) & set(rooms.values()), {rooms["available"], rooms["reserved"]})
        booked = {status: self.room() for status in ("reserved", "checked_in", "cancelled", "checked_out")}
        for status, room in booked.items():
            self.book_fixture(room, status)
        self.assertEqual(self.search() & set(booked.values()), {booked["cancelled"], booked["checked_out"]})
        self.assertEqual(self.search(future) & set(booked.values()), set(booked.values()))
        self.assertIn(rooms["available"], self.search())
        with self.connect() as connection:
            connection.execute("UPDATE rooms SET vmestimost=1 WHERE komnata_id=%s", (rooms["available"],))
        self.assertNotIn(rooms["available"], self.search(replace(self.stay, adults=2)))

    def test_calendar_capacity_counts_and_turnover_match_room_search(self):
        small = self.room(capacity=2, category="Luxury")
        large = self.room(capacity=4, category="Luxury")
        maintenance = self.room("maintenance", 5, "Luxury")
        reserved = self.room("reserved", 4, "Luxury")
        self.book_fixture(large, "reserved")
        self.book_fixture(small, "cancelled")
        result = self.service.calendar_availability(
            actor=self.actor, category="Luxury", party_size=2, start=self.stay.check_in,
            end=self.stay.check_out + timedelta(days=1),
        )
        self.assertEqual(result.maximum_capacity, 4)
        fixtures = {small, large, maintenance, reserved}
        self.assertEqual(result.nights[self.stay.check_in] & fixtures, {small})
        self.assertEqual(result.nights[self.stay.check_out] & fixtures, {small, large, reserved})
        for night, rooms in result.nights.items():
            stay = replace(self.stay, check_in=night, check_out=night + timedelta(days=1),
                           category="Luxury", adults=2)
            self.assertEqual(rooms, self.search(stay))
        full_party = self.service.calendar_availability(
            actor=self.actor, category="Luxury", party_size=4, start=self.stay.check_in,
            end=self.stay.check_out + timedelta(days=1),
        )
        self.assertEqual(full_party.nights[self.stay.check_in], frozenset())
        self.assertIn(large, full_party.nights[self.stay.check_out])

    def test_directory_registration_is_immediately_searchable_and_reused_by_reservation(self):
        directory = GuestService(self.connect)
        guest = self.guest_registration()
        guest_id = directory.register(actor=self.actor, guest=guest)
        results, _ = directory.list_guests(actor=self.actor, search=guest.email)
        self.assertEqual([result.guest_id for result in results], [guest_id])
        with self.assertRaisesRegex(GuestError, "guest_error_duplicate_"):
            directory.register(actor=self.actor, guest=guest)
        draft = reservations.ReservationDraft(self.stay, self.room(), guest_id=guest_id)
        quote = self.service.validate_draft(actor=self.actor, draft=draft)
        confirmation = self.service.confirm(actor=self.actor, draft=draft, reviewed_quote=quote)
        self.assertEqual(confirmation.guest_id, guest_id)

    def test_real_confirmation_persists_only_expected_records(self):
        room = self.room()
        adult = reservations.AdditionalOccupant(1, "adult", "Another", "Adult", date(1980, 1, 1))
        children = tuple(
            reservations.AdditionalOccupant(position, "child", "Synthetic", "Child", age_at_arrival=age)
            for position, age in enumerate((0, 17), start=2)
        )
        stay = replace(self.stay, adults=2, children=2, child_ages=(0, 17))
        draft = reservations.ReservationDraft(
            stay, room, new_guest=self.guest_registration(), occupants=(adult, *children),
            preferences=reservations.ReservationPreferences("twin", "Separate beds", True, "Cot"),
            special_requests="Late arrival",
        )
        quote = self.service.validate_draft(actor=self.actor, draft=draft)
        children_only = tuple(replace(child, position=index) for index, child in enumerate(children, start=1))
        for incomplete_party in ((adult, children[0]), children_only):
            with self.assertRaisesRegex(reservations.ReservationValidationError, "occupant_count_mismatch"):
                self.service.confirm(
                    actor=self.actor, draft=replace(draft, occupants=incomplete_party), reviewed_quote=quote,
                )
        with self.connect() as connection:
            self.assertEqual(connection.execute(
                "SELECT count(*) FROM guests WHERE pochta=%s", (draft.new_guest.email,)
            ).fetchone(), (0,))
        result = self.service.confirm(actor=self.actor, draft=draft, reviewed_quote=quote)
        with self.connect() as connection:
            self.assertEqual(connection.execute(
                """SELECT gost_id, status_broni, vzroslye, deti, itogovaya_cena, osobye_pozhelaniya
                   FROM bookings WHERE bron_id=%s""", (result.booking_id,)
            ).fetchone(), (result.guest_id, "reserved", 2, 2, Decimal("64.30"), "Late arrival"))
            self.assertEqual(connection.execute(
                """SELECT occupant_number, occupant_kind, birth_date, age_at_arrival
                   FROM booking_occupants WHERE bron_id=%s ORDER BY occupant_number""", (result.booking_id,)
            ).fetchall(), [(1, "adult", adult.birth_date, None), (2, "child", None, 0), (3, "child", None, 17)])
            self.assertEqual(connection.execute(
                """SELECT bed_preference, sleeping_arrangement, child_separate_sleeping_place,
                          requested_services FROM booking_preferences WHERE bron_id=%s""", (result.booking_id,)
            ).fetchone(), ("twin", "Separate beds", True, "Cot"))
            self.assertEqual(connection.execute(
                "SELECT status FROM rooms WHERE komnata_id=%s", (room,)
            ).fetchone(), ("available",))
            self.assertEqual(connection.execute(
                "SELECT count(*) FROM payments WHERE bron_id=%s", (result.booking_id,)
            ).fetchone(), (0,))

    def test_postgresql_duplicate_fields_and_changed_quote(self):
        room = self.room()
        new = self.guest_registration()
        draft = reservations.ReservationDraft(self.stay, room, new_guest=new)
        for field, expected in (
            ("phone", "guest_error_duplicate_phone"),
            ("email", "guest_error_duplicate_email"),
            ("document_number", "guest_error_duplicate_document"),
        ):
            selected = replace(draft, new_guest=replace(new, **{field: getattr(self.guest, field)}))
            with self.subTest(field=field), self.assertRaisesRegex(reservations.ReservationValidationError, expected):
                self.service.validate_draft(actor=self.actor, draft=selected)
        quote = self.service.validate_draft(actor=self.actor, draft=draft)
        with self.connect() as connection:
            connection.execute("UPDATE rooms SET cena_za_noch=34.59 WHERE komnata_id=%s", (room,))
        with self.assertRaises(reservations.QuoteReviewRequired) as error:
            self.service.confirm(actor=self.actor, draft=draft, reviewed_quote=quote)
        self.assertEqual(error.exception.current_quote.total, Decimal("69.18"))

    def test_insert_failures_roll_back_all_transaction_writes(self):
        room = self.room()
        stay = replace(self.stay, adults=2)
        draft = reservations.ReservationDraft(
            stay, room, new_guest=self.guest_registration(),
            occupants=(reservations.AdditionalOccupant(1, "adult", "Another", "Adult", date(1980, 1, 1)),),
            preferences=reservations.ReservationPreferences("single"),
        )
        quote = self.service.validate_draft(actor=self.actor, draft=draft)
        for query, field, invalid in (
            ("insert_guest", "birth_date", self.stay.check_in),
            ("insert_reservation", "total", Decimal("-1")),
            ("insert_reservation_occupant", "birth_date", None),
            ("insert_reservation_preferences", "bed_preference", "invalid"),
        ):
            original = getattr(reservations, query)

            def fail_insert(*args, **kwargs):
                kwargs[field] = invalid
                return original(*args, **kwargs)

            with self.subTest(query=query), patch.object(reservations, query, side_effect=fail_insert):
                with self.assertRaises(reservations.ReservationError):
                    self.service.confirm(actor=self.actor, draft=draft, reviewed_quote=quote)
            with self.connect() as connection:
                self.assertEqual(connection.execute(
                    """SELECT EXISTS(SELECT FROM guests WHERE pochta=%s),
                              EXISTS(SELECT FROM bookings WHERE komnata_id=%s)""",
                    (draft.new_guest.email, room),
                ).fetchone(), (False, False))

    def test_concurrent_service_confirms_at_most_one_reservation(self):
        room = self.room()
        quote = self.service.calculate_quote(actor=self.actor, stay=self.stay, room_id=room)
        draft = reservations.ReservationDraft(self.stay, room, guest_id=self.guest_id)
        barrier = Barrier(2)

        def reserve():
            barrier.wait(timeout=10)
            try:
                self.service.confirm(actor=self.actor, draft=draft, reviewed_quote=quote)
                return "committed"
            except reservations.RoomUnavailableError:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(reserve) for _ in range(2)]
            self.assertCountEqual([result.result(timeout=20) for result in results], ("committed", "conflict"))
        with self.connect() as connection:
            self.assertEqual(connection.execute(
                "SELECT count(*) FROM bookings WHERE komnata_id=%s", (room,)
            ).fetchone(), (1,))

    def test_postgresql_exclusion_violation_maps_to_availability_conflict(self):
        room = self.room()
        quote = self.service.calculate_quote(actor=self.actor, stay=self.stay, room_id=room)
        self.book_fixture(room, "reserved")
        draft = reservations.ReservationDraft(self.stay, room, new_guest=self.guest_registration())
        # Simulate a stale precheck; PostgreSQL must still reject the conflicting write.
        with patch.object(reservations, "reservation_room_has_overlap", return_value=False):
            with self.assertRaises(reservations.RoomUnavailableError):
                self.service.confirm(actor=self.actor, draft=draft, reviewed_quote=quote)
        with self.connect() as connection:
            self.assertEqual(connection.execute(
                "SELECT EXISTS(SELECT FROM guests WHERE pochta=%s)", (draft.new_guest.email,)
            ).fetchone(), (False,))

    def test_real_session_rejected_after_account_version_changes(self):
        room = self.room()
        quote = self.service.calculate_quote(actor=self.actor, stay=self.stay, room_id=room)
        draft = reservations.ReservationDraft(self.stay, room, guest_id=self.guest_id)
        with self.connect() as connection:
            connection.execute(
                "UPDATE elio_users SET session_version=session_version+1 WHERE user_id=%s",
                (self.actor.user_id,),
            )
        with self.assertRaises(AuthorizationError):
            self.service.confirm(actor=self.actor, draft=draft, reviewed_quote=quote)

    def test_payment_registration_persists_exact_values_and_preserves_lifecycle(self):
        booking_id, _ = self.transition_booking()
        service = PaymentService(self.connect)
        for method in ("cash", "card", "online"):
            payment_id = service.register(actor=self.actor, booking_id=booking_id, amount="10,25", method=method)
            with self.connect() as connection:
                row = connection.execute(
                    """SELECT bron_id,summa,sposob_oplaty,status_platezha,data_platezha::date,
                              nomer_tranzakcii FROM payments WHERE platezh_id=%s""", (payment_id,),
                ).fetchone()
                self.assertEqual(row, (booking_id, Decimal("10.25"), method, "paid", self.stay.check_in, None))
        self.assertEqual(self.transition_state(booking_id), ("reserved", "reserved"))
        balance = service.get_balance(actor=self.actor, booking_id=booking_id)
        self.assertEqual(balance.remaining, Decimal("33.55"))
        details = bookings.BookingService(self.connect).get_booking_details(actor=self.actor, booking_id=booking_id)
        self.assertEqual(len(details.payments), 3)

    def test_payment_balance_ignores_pending_and_rejects_overpayment(self):
        booking_id, _ = self.transition_booking()
        service = PaymentService(self.connect)
        with self.connect() as connection:
            connection.execute(
                """INSERT INTO payments (bron_id,summa,sposob_oplaty,status_platezha)
                   VALUES (%s,20,'card','pending')""", (booking_id,),
            )
        self.assertEqual(service.get_balance(actor=self.actor, booking_id=booking_id).remaining, Decimal("64.30"))
        service.register(actor=self.actor, booking_id=booking_id, amount="60", method="cash")
        with self.assertRaisesRegex(PaymentError, "payment_error_balance"):
            service.register(actor=self.actor, booking_id=booking_id, amount="4.31", method="card")
        service.register(actor=self.actor, booking_id=booking_id, amount="4.30", method="online")
        self.assertEqual(service.get_balance(actor=self.actor, booking_id=booking_id).remaining, Decimal("0"))

    def test_payment_refund_history_does_not_invent_an_unpaid_balance(self):
        booking_id, _ = self.transition_booking()
        service = PaymentService(self.connect)
        with self.connect() as connection:
            connection.execute(
                """INSERT INTO payments (bron_id,summa,sposob_oplaty,status_platezha)
                   VALUES (%s,20,'card','refunded')""", (booking_id,),
            )
        self.assertIsNone(service.get_balance(actor=self.actor, booking_id=booking_id).remaining)
        service.register(actor=self.actor, booking_id=booking_id, amount="70", method="cash")

    def test_payment_failure_after_insert_rolls_back_receipt(self):
        booking_id, _ = self.transition_booking()
        service = PaymentService(self.connect)
        original = payment_service.insert_booking_payment

        def fail_after_insert(*args, **kwargs):
            original(*args, **kwargs)
            raise psycopg.OperationalError("test-only failed payment write")

        with patch.object(payment_service, "insert_booking_payment", side_effect=fail_after_insert):
            with self.assertRaisesRegex(PaymentError, "payment_error_save"):
                service.register(actor=self.actor, booking_id=booking_id, amount="10", method="cash")
        with self.connect() as connection:
            self.assertEqual(connection.execute(
                "SELECT count(*) FROM payments WHERE bron_id=%s", (booking_id,),
            ).fetchone(), (0,))

    def test_payment_revalidates_employee_and_cannot_pay_missing_booking(self):
        booking_id, _ = self.transition_booking()
        service = PaymentService(self.connect)
        with self.assertRaisesRegex(PaymentError, "payment_error_booking"):
            service.register(actor=self.actor, booking_id=2_147_483_647, amount="10", method="card")
        with self.connect() as connection:
            connection.execute(
                "UPDATE employees SET status_sotrudnika='on_leave' WHERE sotrudnik_id=%s",
                (self.employee_id,),
            )
        with self.assertRaises(AuthorizationError):
            service.register(actor=self.actor, booking_id=booking_id, amount="10", method="card")

    def test_concurrent_payments_cannot_exceed_known_balance(self):
        booking_id, _ = self.transition_booking()
        service = PaymentService(self.connect)
        barrier = Barrier(2)

        def pay():
            barrier.wait(timeout=10)
            try:
                service.register(actor=self.actor, booking_id=booking_id, amount="40", method="cash")
                return "committed"
            except PaymentError as error:
                return error.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(pay) for _ in range(2)]
            self.assertCountEqual(
                [future.result(timeout=20) for future in futures],
                ("committed", "payment_error_balance"),
            )
        self.assertEqual(service.get_balance(actor=self.actor, booking_id=booking_id).remaining, Decimal("24.30"))

    def test_cleaning_completion_records_work_and_prevents_repeats(self):
        _, room_id = self.transition_booking(room_status="cleaning", booking_status="checked_out")
        service = RoomService(self.connect)
        service.complete_cleaning(actor=self.actor, room_id=room_id)
        with self.connect() as connection:
            self.assertEqual(connection.execute(
                "SELECT status,data_poslednei_uborki FROM rooms WHERE komnata_id=%s", (room_id,),
            ).fetchone(), ("available", self.stay.check_in))
            self.assertEqual(connection.execute(
                """SELECT sotrudnik_id,data_uborki,tip_uborki,status_uborki,
                          vremya_okonchaniya IS NOT NULL FROM room_cleaning WHERE komnata_id=%s""", (room_id,),
            ).fetchone(), (self.employee_id, self.stay.check_in, "checkout", "completed", True))
        with self.assertRaisesRegex(CleaningError, "cleaning_invalid"):
            service.complete_cleaning(actor=self.actor, room_id=room_id)

    def test_cleaning_completion_reuses_existing_scheduled_work(self):
        _, room_id = self.transition_booking(room_status="cleaning", booking_status="checked_out")
        with self.connect() as connection:
            job_id = connection.execute(
                """INSERT INTO room_cleaning (komnata_id,sotrudnik_id,data_uborki,tip_uborki,status_uborki)
                   VALUES (%s,%s,CURRENT_DATE,'checkout','scheduled') RETURNING uborka_id""",
                (room_id, self.employee_id),
            ).fetchone()[0]
        RoomService(self.connect).complete_cleaning(actor=self.actor, room_id=room_id)
        with self.connect() as connection:
            self.assertEqual(connection.execute(
                "SELECT uborka_id,status_uborki FROM room_cleaning WHERE komnata_id=%s", (room_id,),
            ).fetchall(), [(job_id, "completed")])

    def test_cleaning_respects_current_reservations_and_half_open_turnover(self):
        service = RoomService(self.connect)
        for booking_status in ("reserved", "checked_in"):
            _, room_id = self.transition_booking(room_status="cleaning", booking_status=booking_status)
            with self.subTest(status=booking_status), self.assertRaisesRegex(CleaningError, "cleaning_conflict"):
                service.complete_cleaning(actor=self.actor, room_id=room_id)
        booking_id, room_id = self.transition_booking(room_status="cleaning")
        with self.connect() as connection:
            connection.execute(
                """UPDATE bookings SET data_broni=CURRENT_DATE-2,data_zaezda=CURRENT_DATE-2,
                   data_viezda=CURRENT_DATE WHERE bron_id=%s""", (booking_id,),
            )
        service.complete_cleaning(actor=self.actor, room_id=room_id)
        with self.connect() as connection:
            self.assertEqual(connection.execute("SELECT status FROM rooms WHERE komnata_id=%s", (room_id,)).fetchone(), ("available",))
        _, future_room = self.transition_booking(room_status="cleaning", arrival=self.stay.check_in + timedelta(days=1))
        service.complete_cleaning(actor=self.actor, room_id=future_room)

    def test_cleaning_update_failure_rolls_back_room_and_job(self):
        from services import room_service
        _, room_id = self.transition_booking(room_status="cleaning", booking_status="checked_out")
        original = room_service.make_cleaned_room_available

        def fail_after_update(*args):
            original(*args)
            raise psycopg.OperationalError("test-only completion failure")

        with patch.object(room_service, "make_cleaned_room_available", side_effect=fail_after_update):
            with self.assertRaisesRegex(CleaningError, "cleaning_save_error"):
                RoomService(self.connect).complete_cleaning(actor=self.actor, room_id=room_id)
        with self.connect() as connection:
            self.assertEqual(connection.execute("SELECT status FROM rooms WHERE komnata_id=%s", (room_id,)).fetchone(), ("cleaning",))
            self.assertEqual(connection.execute("SELECT count(*) FROM room_cleaning WHERE komnata_id=%s", (room_id,)).fetchone(), (0,))

    def test_concurrent_cleaning_completion_records_once(self):
        _, room_id = self.transition_booking(room_status="cleaning", booking_status="checked_out")
        service = RoomService(self.connect)
        barrier = Barrier(2)

        def complete():
            barrier.wait(timeout=10)
            try:
                service.complete_cleaning(actor=self.actor, room_id=room_id)
                return "committed"
            except CleaningError as error:
                return str(error)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(complete) for _ in range(2)]
            self.assertCountEqual([future.result(timeout=20) for future in futures], ("committed", "cleaning_invalid"))
        with self.connect() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM room_cleaning WHERE komnata_id=%s", (room_id,)).fetchone(), (1,))

    def test_cleaning_revalidates_inactive_account(self):
        _, room_id = self.transition_booking(room_status="cleaning", booking_status="checked_out")
        with self.connect() as connection:
            connection.execute("UPDATE elio_users SET is_active=false WHERE user_id=%s", (self.actor.user_id,))
        with self.assertRaises(AuthorizationError):
            RoomService(self.connect).complete_cleaning(actor=self.actor, room_id=room_id)

    def test_reception_dashboard_counts_match_hotel_date_semantics(self):
        service = ReceptionDashboardService(self.connect)
        before = service.load(actor=self.actor)
        self.transition_booking()
        self.transition_booking(room_status="available", arrival=self.stay.check_in + timedelta(days=1))
        departing, _ = self.transition_booking(room_status="occupied", booking_status="checked_in")
        with self.connect() as connection:
            connection.execute(
                """UPDATE bookings SET data_broni=CURRENT_DATE-1,data_zaezda=CURRENT_DATE-1,
                   data_viezda=CURRENT_DATE WHERE bron_id=%s""", (departing,),
            )
        after = service.load(actor=self.actor)
        self.assertEqual(after.hotel_date, self.stay.check_in)
        self.assertEqual((after.arrivals, after.departures, after.occupied, after.available, after.upcoming),
                         (before.arrivals + 1, before.departures + 1, before.occupied + 1,
                          before.available + 1, before.upcoming + 1))
        self.assertLessEqual(len(after.reservations), 5)
        self.assertTrue(all(booking.arrival > after.hotel_date for booking in after.reservations))

    def test_standalone_payment_directory_reads_real_receipt_and_filters(self):
        booking_id, _ = self.transition_booking()
        service = PaymentService(self.connect)
        payment_id = service.register(actor=self.actor, booking_id=booking_id, amount="10.50", method="cash")
        payments, _ = service.list_payments(actor=self.actor, status="paid")
        receipt = next(payment for payment in payments if payment.payment_id == payment_id)
        self.assertEqual((receipt.booking_id, receipt.amount, receipt.method, receipt.status),
                         (booking_id, Decimal("10.50"), "cash", "paid"))
        self.assertTrue(all(payment.status == "paid" for payment in payments))
        self.assertEqual(service.list_payments(actor=self.actor, page=100000), ((), False))

    def transition_booking(self, *, room_status="reserved", booking_status="reserved", arrival=None):
        room_id = self.room(room_status)
        arrival = arrival or self.stay.check_in
        with self.connect() as connection, connection.cursor() as cursor:
            booking_id = insert_reservation(
                cursor, guest_id=self.guest_id, room_id=room_id, check_in=arrival,
                check_out=arrival + timedelta(days=2), adults=1, children=0,
                total=Decimal("64.30"), special_requests=None,
            )
            cursor.execute(
                "UPDATE bookings SET status_broni=%s WHERE bron_id=%s",
                (booking_status, booking_id),
            )
        return booking_id, room_id

    def transition_state(self, booking_id):
        with self.connect() as connection:
            return connection.execute(
                """SELECT b.status_broni, r.status FROM bookings b
                   JOIN rooms r ON r.komnata_id=b.komnata_id WHERE b.bron_id=%s""",
                (booking_id,),
            ).fetchone()

    def test_check_in_and_check_out_update_booking_and_room_without_payments(self):
        service = bookings.BookingService(self.connect)
        for room_status in ("reserved", "available"):
            with self.subTest(room_status=room_status):
                booking_id, _ = self.transition_booking(room_status=room_status)
                service.check_in(actor=self.actor, booking_id=booking_id)
                self.assertEqual(self.transition_state(booking_id), ("checked_in", "occupied"))
                service.check_out(actor=self.actor, booking_id=booking_id)
                self.assertEqual(self.transition_state(booking_id), ("checked_out", "cleaning"))
                with self.connect() as connection:
                    self.assertEqual(connection.execute(
                        "SELECT count(*) FROM payments WHERE bron_id=%s", (booking_id,),
                    ).fetchone(), (0,))

    def test_early_check_in_and_invalid_transitions_leave_both_states_unchanged(self):
        service = bookings.BookingService(self.connect)
        booking_id, _ = self.transition_booking(arrival=self.stay.check_in + timedelta(days=1))
        with self.assertRaisesRegex(bookings.BookingTransitionError, "booking_transition_early"):
            service.check_in(actor=self.actor, booking_id=booking_id)
        self.assertEqual(self.transition_state(booking_id), ("reserved", "reserved"))
        for status in ("cancelled", "checked_out", "checked_in"):
            with self.subTest(status=status):
                booking_id, _ = self.transition_booking(booking_status=status)
                with self.assertRaisesRegex(bookings.BookingTransitionError, "booking_transition_invalid"):
                    service.check_in(actor=self.actor, booking_id=booking_id)
                self.assertEqual(self.transition_state(booking_id), (status, "reserved"))
        for status in ("reserved", "cancelled", "checked_out"):
            with self.subTest(check_out_from=status):
                booking_id, _ = self.transition_booking(booking_status=status)
                with self.assertRaisesRegex(bookings.BookingTransitionError, "booking_transition_invalid"):
                    service.check_out(actor=self.actor, booking_id=booking_id)
                self.assertEqual(self.transition_state(booking_id), (status, "reserved"))

    def test_repeated_check_in_and_check_out_are_rejected(self):
        service = bookings.BookingService(self.connect)
        booking_id, _ = self.transition_booking()
        service.check_in(actor=self.actor, booking_id=booking_id)
        with self.assertRaisesRegex(bookings.BookingTransitionError, "booking_transition_invalid"):
            service.check_in(actor=self.actor, booking_id=booking_id)
        self.assertEqual(self.transition_state(booking_id), ("checked_in", "occupied"))
        service.check_out(actor=self.actor, booking_id=booking_id)
        with self.assertRaisesRegex(bookings.BookingTransitionError, "booking_transition_invalid"):
            service.check_out(actor=self.actor, booking_id=booking_id)
        self.assertEqual(self.transition_state(booking_id), ("checked_out", "cleaning"))

    def test_check_in_rejects_rooms_that_are_not_operationally_ready(self):
        service = bookings.BookingService(self.connect)
        for room_status in ("occupied", "cleaning", "maintenance"):
            with self.subTest(room_status=room_status):
                booking_id, _ = self.transition_booking(room_status=room_status)
                with self.assertRaisesRegex(bookings.BookingTransitionError, "booking_transition_room"):
                    service.check_in(actor=self.actor, booking_id=booking_id)
                self.assertEqual(self.transition_state(booking_id), ("reserved", room_status))

    def test_check_out_rejects_a_room_that_is_not_occupied(self):
        service = bookings.BookingService(self.connect)
        booking_id, _ = self.transition_booking(room_status="maintenance", booking_status="checked_in")
        with self.assertRaisesRegex(bookings.BookingTransitionError, "booking_transition_room"):
            service.check_out(actor=self.actor, booking_id=booking_id)
        self.assertEqual(self.transition_state(booking_id), ("checked_in", "maintenance"))

    def test_check_in_rejects_another_checked_in_guest_after_scheduled_departure(self):
        service = bookings.BookingService(self.connect)
        booking_id, room_id = self.transition_booking()
        with self.connect() as connection:
            connection.execute(
                """INSERT INTO bookings
                   (gost_id, komnata_id, data_broni, data_zaezda, data_viezda,
                    vzroslye, deti, itogovaya_cena, status_broni)
                   VALUES (%s, %s, CURRENT_DATE-2, CURRENT_DATE-2, CURRENT_DATE,
                           1, 0, 64.30, 'checked_in')""",
                (self.guest_id, room_id),
            )
        with self.assertRaisesRegex(bookings.BookingTransitionError, "booking_transition_room"):
            service.check_in(actor=self.actor, booking_id=booking_id)
        self.assertEqual(self.transition_state(booking_id), ("reserved", "reserved"))

    def test_transition_database_failures_roll_back_even_completed_first_update(self):
        service = bookings.BookingService(self.connect)
        for operation, initial_booking, initial_room in (
            ("check_in", "reserved", "reserved"),
            ("check_out", "checked_in", "occupied"),
        ):
            for query in ("update_booking_transition", "update_room_transition"):
                with self.subTest(operation=operation, query=query):
                    booking_id, _ = self.transition_booking(
                        room_status=initial_room, booking_status=initial_booking,
                    )
                    original = getattr(bookings, query)

                    def write_then_fail(*args, **kwargs):
                        original(*args, **kwargs)
                        raise psycopg.OperationalError("forced test-only write failure")

                    with patch.object(bookings, query, side_effect=write_then_fail):
                        with self.assertRaises(bookings.BookingTransitionError):
                            getattr(service, operation)(actor=self.actor, booking_id=booking_id)
                    self.assertEqual(self.transition_state(booking_id), (initial_booking, initial_room))

    def test_transitions_revalidate_live_account_and_employment(self):
        service = bookings.BookingService(self.connect)
        booking_id, _ = self.transition_booking()
        for table, column, value, original in (
            ("elio_users", "is_active", False, True),
            ("employees", "status_sotrudnika", "on_leave", "active"),
            ("employees", "dolzhnost", "Manager", "Receptionist"),
            ("elio_users", "must_change_password", True, False),
            ("elio_users", "session_version", 1, 0),
        ):
            with self.subTest(column=column):
                actor = self.auth.authenticate(self.tag, self.password)
                self.addCleanup(self.auth.logout, actor)
                id_column = "employee_id" if table == "elio_users" else "sotrudnik_id"
                with self.connect() as connection:
                    connection.execute(
                        f"UPDATE {table} SET {column}=%s WHERE {id_column}=%s",
                        (value, self.employee_id),
                    )
                try:
                    with self.assertRaises(AuthorizationError):
                        service.check_in(actor=actor, booking_id=booking_id)
                    self.assertEqual(self.transition_state(booking_id), ("reserved", "reserved"))
                finally:
                    with self.connect() as connection:
                        connection.execute(
                            f"UPDATE {table} SET {column}=%s WHERE {id_column}=%s",
                            (original, self.employee_id),
                        )

    def test_concurrent_transitions_same_booking_commit_exactly_once(self):
        service = bookings.BookingService(self.connect)
        for operation, initial_booking, initial_room, final_states in (
            ("check_in", "reserved", "reserved", ("checked_in", "occupied")),
            ("check_out", "checked_in", "occupied", ("checked_out", "cleaning")),
        ):
            with self.subTest(operation=operation):
                booking_id, _ = self.transition_booking(
                    room_status=initial_room, booking_status=initial_booking,
                )
                barrier = Barrier(2)

                def transition():
                    barrier.wait(timeout=10)
                    try:
                        getattr(service, operation)(actor=self.actor, booking_id=booking_id)
                        return "committed"
                    except bookings.BookingTransitionError as error:
                        return error.code

                with ThreadPoolExecutor(max_workers=2) as pool:
                    futures = [pool.submit(transition) for _ in range(2)]
                    self.assertCountEqual(
                        [future.result(timeout=20) for future in futures],
                        ("committed", "booking_transition_invalid"),
                    )
                self.assertEqual(self.transition_state(booking_id), final_states)
