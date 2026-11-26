"""Disposable-only, rollback-scoped shift integration checks; no record deletion."""
import os, unittest
from contextlib import contextmanager
from datetime import time, timedelta
from concurrent.futures import ThreadPoolExecutor
from tests import test_owner_cleaning_postgres as fixtures
from services.owner_shift_service import OwnerShiftService, ShiftError

@unittest.skipUnless(os.getenv('ELIO_TEST_OWNER_SHIFTS') == '1', 'requires disposable PostgreSQL')
class ShiftPostgresTests(unittest.TestCase):
    connect = fixtures.OwnerCleaningPostgresTests.connect
    scope = fixtures.OwnerCleaningPostgresTests.scope
    make_employee = fixtures.OwnerCleaningPostgresTests.make_employee

    def setUp(self):
        fixtures.OwnerCleaningPostgresTests.setUp(self)
        self.service = OwnerShiftService(self.scope)

    def save(self, **changes):
        return self.service.save(**dict(actor=self.owner, employee_id=self.employee, scheduled_on=self.today, start_time=time(22), end_time=time(6), kind='night', area='Rooms / Housekeeping') | changes)

    def test_overnight_overlap_adjacent_edit_and_history(self):
        sid = self.save()
        with self.assertRaisesRegex(ShiftError, 'overlap'):
            self.save(scheduled_on=self.today + timedelta(days=1), start_time=time(5), end_time=time(7))
        self.save(scheduled_on=self.today + timedelta(days=1), start_time=time(6), end_time=time(7))
        self.save(shift_id=sid, start_time=time(21))
        self.service.transition(actor=self.owner, shift_id=sid, target='completed')
        with self.assertRaisesRegex(ShiftError, 'transition_error'):
            self.save(shift_id=sid)
        with self.assertRaisesRegex(ShiftError, 'overlap'):
            self.save(start_time=time(23), end_time=time(1))

    def test_cancel_absence_ineligible_and_mapping(self):
        sid = self.save()
        self.service.transition(actor=self.owner, shift_id=sid, target='cancelled')
        sid = self.save()
        self.service.transition(actor=self.owner, shift_id=sid, target='absent')
        self.save()
        with self.assertRaisesRegex(ShiftError, 'area_error'):
            self.save(area='Reception')
        self.db.execute("UPDATE employees SET status_sotrudnika='on_leave' WHERE sotrudnik_id=%s", (self.employee,))
        with self.assertRaisesRegex(ShiftError, 'employee_error'):
            self.save()

    def test_actual_read_filters(self):
        service = OwnerShiftService(self.connect)
        rows, _ = service.list_shifts(actor=self.owner)
        self.assertTrue(rows)
        for row in rows[:2]:
            self.assertEqual(service.get_details(actor=self.owner, shift_id=row.shift_id), row)
        employees, mapping = service.choices(actor=self.owner)
        self.assertTrue(employees)
        self.assertTrue(mapping)
        rows, _ = service.list_shifts(actor=self.owner, status='completed')
        self.assertTrue(all((r.status == 'completed' for r in rows)))

    def test_concurrent_create_and_edit_serialize_employee_lock(self):
        employee = self.db.execute("SELECT sotrudnik_id FROM employees WHERE dolzhnost='Housekeeper' AND status_sotrudnika='active' ORDER BY sotrudnik_id LIMIT 1").fetchone()[0]
        sid = self.save(employee_id=employee, scheduled_on=self.today + timedelta(days=3000))
        other = OwnerShiftService(self.connect)
        for shift_id in (None, self.db.execute('SELECT smena_id FROM work_shifts WHERE sotrudnik_id=%s ORDER BY smena_id LIMIT 1', (employee,)).fetchone()[0]):
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(other.save, actor=self.owner, employee_id=employee, scheduled_on=self.today + timedelta(days=3000), start_time=time(23), end_time=time(3), kind='night', area='Rooms / Housekeeping', shift_id=shift_id)
                with self.assertRaisesRegex(ShiftError, 'stale'):
                    future.result(timeout=8)
