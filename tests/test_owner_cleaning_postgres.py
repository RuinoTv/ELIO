"""Opt-in cleaning integration tests. All test writes are rolled back; no DELETEs."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from database.connection import get_connection
from database import queries as q
from services.owner_cleaning_service import OwnerCleaningError, OwnerCleaningService
from services.room_service import CleaningError, RoomService
from tests.session_fixtures import issue_session


TARGET = "RRRT_reservation_service_test"


@unittest.skipUnless(os.getenv("ELIO_TEST_OWNER_CLEANING") == "1", "requires disposable PostgreSQL")
class OwnerCleaningPostgresTests(unittest.TestCase):
    def connect(self):
        if os.getenv("DB_NAME") != TARGET:
            raise RuntimeError("Owner cleaning tests require the disposable database override")
        connection = get_connection()
        try:
            connection.autocommit = True
            connection.execute("SET default_transaction_read_only=on")
            if connection.execute("SELECT current_database()").fetchone() != (TARGET,):
                raise RuntimeError("Unexpected cleaning test database")
            connection.execute("SET default_transaction_read_only=off")
            connection.execute("SET lock_timeout='500ms'")
            connection.execute("SET statement_timeout='5s'")
            connection.autocommit = False
            return connection
        except BaseException:
            connection.close()
            raise

    def setUp(self):
        self.db = self.connect()
        self.addCleanup(self.db.close)
        self.addCleanup(self.db.rollback)
        # Every service write gets a real SAVEPOINT within this rollback-only outer transaction.
        self.service = OwnerCleaningService(self.scope)
        self.today = self.db.execute("SELECT CURRENT_DATE").fetchone()[0]
        row = self.db.execute("""SELECT user_id,username,session_version FROM elio_users
            WHERE user_role='owner' AND is_active AND NOT must_change_password AND employee_id IS NULL
            ORDER BY user_id LIMIT 1""").fetchone()
        self.assertIsNotNone(row, "Disposable database needs an active Owner")
        self.owner = issue_session(self, row[0], row[1], "owner", None, version=row[2])
        self.room_number = uuid4().hex[:10]
        self.room_id = self.db.execute("""INSERT INTO rooms
            (nomer_komnaty,etazh,kategoriya,vmestimost,cena_za_noch,status,trebuemyi_uroven_dostupa)
            VALUES (%s,1,'Economy',2,100,'available',1) RETURNING komnata_id""", (self.room_number,)).fetchone()[0]
        self.employee = self.make_employee()

    @contextmanager
    def scope(self):
        with self.db.transaction():
            yield self.db

    def make_employee(self, *, status="active", position="Housekeeper"):
        tag = uuid4().hex
        number = int(tag[:12], 16) % 10000000
        phone = f"+7 799 {number // 10000:03d} {number // 100 % 100:02d} {number % 100:02d}"
        return self.db.execute("""INSERT INTO employees
            (imya,familiya,data_rozhdeniya,telefon,pochta,dolzhnost,data_priema,zarplata,
             chasov_v_nedelyu,uroven_dostupa,status_sotrudnika)
            VALUES ('Synthetic','Cleaning','1990-01-01',%s,%s,%s,CURRENT_DATE,1,40,1,%s)
            RETURNING sotrudnik_id""", (phone, tag + "@example.test", position, status)).fetchone()[0]

    def create(self, **kwargs):
        values = dict(actor=self.owner, room_id=self.room_id, employee_id=self.employee,
                      scheduled_on=self.today, kind="checkout", notes="Synthetic cleaning test") | kwargs
        return self.service.create_task(**values)

    def states(self, task_id):
        return self.db.execute("""SELECT c.status_uborki,c.sotrudnik_id,c.primechaniya,r.status
            FROM room_cleaning c JOIN rooms r USING(komnata_id) WHERE uborka_id=%s""", (task_id,)).fetchone()

    def test_actual_reads_filters_history_choices_and_parameterization(self):
        reads = OwnerCleaningService(self.connect)
        tasks, _ = reads.list_tasks(actor=self.owner)
        rooms, employees = reads.choices(actor=self.owner)
        self.assertTrue(rooms)
        with self.connect() as connection:
            expected = connection.execute("SELECT sotrudnik_id FROM employees WHERE dolzhnost='Housekeeper' AND status_sotrudnika='active'").fetchall()
        self.assertEqual({employee[0] for employee in employees}, {row[0] for row in expected})
        for status in ("scheduled", "in_progress", "completed", "cancelled"):
            filtered, _ = reads.list_tasks(actor=self.owner, status=status)
            self.assertTrue(all(task.status == status for task in filtered))
        self.assertEqual(reads.list_tasks(actor=self.owner, search="%';not-a-room--"), ((), False))
        if tasks:
            task = tasks[0]
            self.assertEqual(reads.get_details(actor=self.owner, task_id=task.task_id), task)
            history, _ = reads.list_tasks(actor=self.owner, room_id=task.room_id, sort_by="id", descending=False)
            self.assertTrue(all(entry.room_id == task.room_id for entry in history))

    def test_creation_reassignment_start_completion_and_repeated_actions(self):
        task = self.create()
        self.assertEqual(self.states(task)[::3], ("scheduled", "available"))
        other = self.make_employee()
        self.service.assign(actor=self.owner, task_id=task, employee_id=other)
        self.assertEqual(self.states(task)[1], other)
        self.assertIn(f"{self.employee} → {other}", self.states(task)[2])
        self.service.transition(actor=self.owner, task_id=task, target="in_progress")
        self.assertEqual(self.states(task)[::3], ("in_progress", "cleaning"))
        with self.assertRaises(OwnerCleaningError):
            self.service.transition(actor=self.owner, task_id=task, target="in_progress")
        self.service.transition(actor=self.owner, task_id=task, target="completed")
        completed = self.states(task)
        self.assertEqual((completed[0], completed[1], completed[3]), ("completed", other, "available"))
        self.assertIn("Owner", completed[2])
        self.assertNotIn("Reception", completed[2])
        self.assertEqual(self.db.execute("SELECT data_poslednei_uborki FROM rooms WHERE komnata_id=%s", (self.room_id,)).fetchone()[0], self.today)
        with self.assertRaises(OwnerCleaningError):
            self.service.transition(actor=self.owner, task_id=task, target="completed")
        self.db.rollback()
        with self.connect() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM rooms WHERE komnata_id=%s", (self.room_id,)).fetchone(), (0,))
            self.assertEqual(connection.execute("SELECT count(*) FROM room_cleaning WHERE uborka_id=%s", (task,)).fetchone(), (0,))

    def test_duplicate_open_task_cancellation_and_future_start(self):
        task = self.create(scheduled_on=self.today + timedelta(days=1))
        with self.assertRaisesRegex(OwnerCleaningError, "open_task"):
            self.create()
        with self.assertRaisesRegex(OwnerCleaningError, "future"):
            self.service.transition(actor=self.owner, task_id=task, target="in_progress")
        self.db.execute("UPDATE rooms SET status='cleaning' WHERE komnata_id=%s", (self.room_id,))
        self.service.transition(actor=self.owner, task_id=task, target="cancelled")
        self.assertEqual(self.states(task)[::3], ("cancelled", "cleaning"))
        with self.assertRaises(OwnerCleaningError):
            self.service.transition(actor=self.owner, task_id=task, target="cancelled")
        self.assertIsInstance(self.create(), int)

    def test_current_employee_eligibility_is_rechecked(self):
        task = self.create()
        for state in ("on_leave", "probation", "dismissed"):
            employee = self.make_employee(status=state)
            with self.assertRaisesRegex(OwnerCleaningError, "employee_error"):
                self.service.assign(actor=self.owner, task_id=task, employee_id=employee)
        supervisor = self.make_employee(position="Housekeeping Supervisor")
        with self.assertRaisesRegex(OwnerCleaningError, "employee_error"):
            self.service.assign(actor=self.owner, task_id=task, employee_id=supervisor)
        self.db.execute("UPDATE employees SET status_sotrudnika='on_leave' WHERE sotrudnik_id=%s", (self.employee,))
        with self.assertRaisesRegex(OwnerCleaningError, "employee_error"):
            self.service.transition(actor=self.owner, task_id=task, target="in_progress")
        self.assertEqual(self.states(task)[0], "scheduled")

    def test_active_booking_conflicts_and_failed_room_update_roll_back_task(self):
        task = self.create()
        self.service.transition(actor=self.owner, task_id=task, target="in_progress")
        before = self.states(task)
        with patch.object(q, "make_cleaned_room_available", return_value=False):
            with self.assertRaisesRegex(OwnerCleaningError, "stale"):
                self.service.transition(actor=self.owner, task_id=task, target="completed")
        self.assertEqual(self.states(task), before)
        guest = self.db.execute("SELECT gost_id FROM guests ORDER BY gost_id LIMIT 1").fetchone()[0]
        with self.db.cursor() as cursor:
            booking = q.insert_reservation(cursor, guest_id=guest, room_id=self.room_id, check_in=self.today,
                check_out=self.today + timedelta(days=2), adults=1, children=0, total=200, special_requests=None)
        for status in ("reserved", "checked_in"):
            self.db.execute("UPDATE bookings SET status_broni=%s WHERE bron_id=%s", (status, booking))
            with self.assertRaisesRegex(OwnerCleaningError, "room_conflict"):
                self.service.transition(actor=self.owner, task_id=task, target="completed")
            self.assertEqual(self.states(task), before)
        self.db.execute("UPDATE bookings SET status_broni='cancelled' WHERE bron_id=%s", (booking,))
        self.service.transition(actor=self.owner, task_id=task, target="completed")
        self.assertEqual(self.states(task)[::3], ("completed", "available"))

    def _existing_cancelled_in_outer_transaction(self):
        row = self.db.execute("SELECT uborka_id,komnata_id FROM room_cleaning WHERE status_uborki='scheduled' ORDER BY uborka_id LIMIT 1").fetchone()
        self.assertIsNotNone(row, "Disposable database needs an existing scheduled task for contention checks")
        self.service.transition(actor=self.owner, task_id=row[0], target="cancelled")
        return row

    def test_concurrent_owner_operation_waits_on_room_and_cannot_write(self):
        task, _ = self._existing_cancelled_in_outer_transaction()
        other = OwnerCleaningService(self.connect)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(other.transition, actor=self.owner, task_id=task, target="cancelled")
            with self.assertRaisesRegex(OwnerCleaningError, "stale"):
                future.result(timeout=8)
        self.assertEqual(self.states(task)[0], "cancelled")
        self.db.rollback()
        with self.connect() as connection:
            self.assertEqual(connection.execute("SELECT status_uborki FROM room_cleaning WHERE uborka_id=%s", (task,)).fetchone(), ("scheduled",))

    def test_concurrent_reception_completion_serializes_on_same_room(self):
        task, room = self._existing_cancelled_in_outer_transaction()
        row = self.db.execute("""SELECT u.user_id,u.username,u.employee_id,u.session_version FROM elio_users u
            JOIN employees e ON e.sotrudnik_id=u.employee_id WHERE u.user_role='employee' AND u.is_active
            AND NOT u.must_change_password AND e.dolzhnost='Receptionist' AND e.status_sotrudnika='active'
            ORDER BY u.user_id LIMIT 1""").fetchone()
        self.assertIsNotNone(row, "Disposable database needs an active Reception account")
        actor = issue_session(self, row[0], row[1], "employee", row[2], version=row[3])
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(RoomService(self.connect).complete_cleaning, actor=actor, room_id=room)
            with self.assertRaisesRegex(CleaningError, "cleaning_save_error"):
                future.result(timeout=8)
        self.assertEqual(self.states(task)[0], "cancelled")
