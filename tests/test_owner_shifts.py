"""Scheduling authorization, interval, SQL and offscreen navigation checks."""
import os, unittest
from datetime import date, time, timedelta
from dataclasses import astuple, replace
from unittest.mock import Mock, MagicMock, patch
import psycopg
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from services.owner_shift_service import OwnerShiftService, Shift, ShiftError, interval
from services.permissions import AuthorizationError
from database import queries as q
from tests.session_fixtures import issue_session
from ui.owner.shifts_page import OwnerShiftsPage, ShiftEditDialog
from ui.owner.owner_dashboard import OwnerDashboardWidget
from localization import tr
DAY = date(2026, 11, 19)
ROW = Shift(7, 12, 'Test Employee', 'Housekeeper', DAY, time(22), time(6), 'night', 'Rooms / Housekeeping', 'scheduled', 'note')
OWNER = ('owner', None, True, None, None, False, 0)
CHOICES = ([(12, 'Test Employee', 'Housekeeper')], [('Housekeeper', 'Rooms / Housekeeping')])

class ShiftServiceTests(unittest.TestCase):

    def setUp(self):
        self.owner = issue_session(self, 1, 'owner', 'owner', None)
        self.c = MagicMock()
        self.c.__enter__.return_value = self.c
        self.cur = self.c.cursor.return_value.__enter__.return_value
        self.cur.fetchone.return_value = OWNER
        self.connect = Mock(return_value=self.c)
        self.s = OwnerShiftService(self.connect)

    def save(self, **changes):
        return self.s.save(**dict(actor=self.owner, employee_id=12, scheduled_on=DAY, start_time=time(22), end_time=time(6), kind='night', area=ROW.area) | changes)

    def test_overnight_and_equal_time(self):
        start, end = interval(DAY, time(22), time(6))
        self.assertEqual(end.date(), DAY + timedelta(days=1))
        self.assertEqual(end - start, timedelta(hours=8))
        with self.assertRaises(ShiftError):
            interval(DAY, time(6), time(6))

    def test_reject_non_owner_all_methods(self):
        for actor in (None, object(), issue_session(self, 2, 'employee', 'employee', 17), replace(self.owner)):
            for call in (lambda: self.s.list_shifts(actor=actor), lambda: self.s.choices(actor=actor), lambda: self.s.get_details(actor=actor, shift_id=7), lambda: self.save(actor=actor), lambda: self.s.transition(actor=actor, shift_id=7, target='cancelled')):
                with self.assertRaises(AuthorizationError):
                    call()
        self.connect.assert_not_called()

    def test_revoked_database_owner(self):
        self.cur.fetchone.return_value = ('owner', None, False, None, None, False, 0)
        with self.assertRaises(AuthorizationError):
            self.s.list_shifts(actor=self.owner)

    def test_listing_parameterization_pagination_and_allowlist(self):
        self.cur.fetchall.return_value = [astuple(ROW)] * 31
        rows, more = self.s.list_shifts(actor=self.owner, search="x%'", status='scheduled', kind='night', area=ROW.area, start=DAY, end=DAY, page=2, sort_by='employee')
        self.assertEqual((len(rows), more), (30, True))
        sql, params = self.cur.execute.call_args.args
        self.assertNotIn("x%'", sql)
        self.assertEqual(params[-2:], (31, 60))
        self.assertIn(ROW.area, params)
        for args in ({'sort_by': 'date;DROP'}, {'page': True}, {'status': 'bad'}, {'start': DAY, 'end': DAY - timedelta(days=1)}):
            with self.assertRaises(ShiftError):
                self.s.list_shifts(actor=self.owner, **args)

    def test_empty_and_database_error(self):
        self.cur.fetchall.return_value = []
        self.assertEqual(self.s.list_shifts(actor=self.owner), ((), False))
        self.connect.side_effect = psycopg.OperationalError('private')
        with self.assertRaisesRegex(ShiftError, '^shift_db_error$'):
            self.s.choices(actor=self.owner)

    def test_create_edit_eligibility_and_overlap(self):
        with patch.object(q, 'lock_employee_for_account', return_value={'dolzhnost': 'Housekeeper', 'status_sotrudnika': 'active'}) as lock, patch.object(q, 'shift_employee_areas', return_value={ROW.area}), patch.object(q, 'shift_has_overlap', return_value=False) as overlap, patch.object(q, 'save_owner_shift', return_value=7), patch.object(q, 'get_owner_shift', return_value=astuple(ROW)):
            self.assertEqual(self.save(), 7)
            self.assertEqual(self.save(shift_id=7), 7)
            lock.assert_called_with(self.cur, 12)
            overlap.return_value = True
            with self.assertRaisesRegex(ShiftError, 'overlap'):
                self.save()
            overlap.return_value = False
            for status in ('on_leave', 'probation', 'dismissed'):
                lock.return_value = {'dolzhnost': 'Housekeeper', 'status_sotrudnika': status}
                with self.assertRaisesRegex(ShiftError, 'employee_error'):
                    self.save()

    def test_area_and_historical_edit_rejected(self):
        with patch.object(q, 'lock_employee_for_account', return_value={'dolzhnost': 'Housekeeper', 'status_sotrudnika': 'active'}), patch.object(q, 'shift_employee_areas', return_value=set()), patch.object(q, 'get_owner_shift', return_value=astuple(replace(ROW, status='completed'))):
            with self.assertRaisesRegex(ShiftError, 'area_error'):
                self.save()
            with self.assertRaisesRegex(ShiftError, 'transition_error'):
                self.save(shift_id=7)

    def test_transitions_and_repeats(self):
        with patch.object(q, 'get_owner_shift', return_value=astuple(ROW)) as read, patch.object(q, 'lock_employee_for_account'), patch.object(q, 'shift_has_overlap', return_value=False), patch.object(q, 'transition_owner_shift', return_value=True):
            for target in ('completed', 'absent', 'cancelled'):
                self.s.transition(actor=self.owner, shift_id=7, target=target)
            read.return_value = astuple(replace(ROW, status='completed'))
            with self.assertRaisesRegex(ShiftError, 'transition_error'):
                self.s.transition(actor=self.owner, shift_id=7, target='completed')

    def test_overlap_sql_half_open_and_overnight(self):
        q.shift_has_overlap(self.cur, 12, *interval(DAY, time(22), time(6)), 7)
        sql, params = self.cur.execute.call_args.args
        self.assertIn("interval '1 day'", sql)
        self.assertIn('vremya_nachala < %s', sql)
        self.assertIn(' > %s', sql)
        self.assertEqual(params[:3], (12, 7, 7))

class ShiftUiTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        os.environ['QT_QPA_PLATFORM'] = 'offscreen'
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.owner = issue_session(self, 1, 'owner', 'owner', None)
        self.s = Mock()
        self.s.choices.return_value = CHOICES
        self.s.list_shifts.return_value = ((ROW,), False)

    def test_navigation(self):
        shell = OwnerDashboardWidget(self.owner)
        self.addCleanup(shell.close)
        page = shell._pages['shifts']
        self.assertIsInstance(page, OwnerShiftsPage)
        page.service = self.s
        shell._show_section('shifts')
        self.assertIs(shell.page_stack.currentWidget(), page)
        self.s.list_shifts.assert_called_once()

    def test_form_overnight_save_and_reentry(self):
        dialog = ShiftEditDialog(self.owner, self.s, CHOICES, shift=ROW)
        self.addCleanup(dialog.close)
        dialog.submit()
        dialog.submit()
        self.s.save.assert_called_once()
        self.assertEqual(self.s.save.call_args.kwargs['end_time'], time(6))

    def test_confirmation_refresh_and_filters(self):
        page = OwnerShiftsPage(self.owner, self.s)
        self.addCleanup(page.close)
        page.reload()
        page.table.selectRow(0)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            page.transition('completed')
        self.s.transition.assert_not_called()
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            page.transition('completed')
        self.s.transition.assert_called_once_with(actor=self.owner, shift_id=7, target='completed')
        self.assertEqual(self.s.list_shifts.call_count, 2)
        page.area.setCurrentIndex(1)
        page.apply()
        self.assertEqual(self.s.list_shifts.call_args.kwargs['area'], ROW.area)

    def test_failed_reload_clears_pagination_and_recovers_at_first_page(self):
        for operation in ('choices', 'list_shifts'):
            with self.subTest(operation=operation):
                page = OwnerShiftsPage(self.owner, self.s)
                self.addCleanup(page.close)
                self.s.list_shifts.return_value = ((ROW,), True)
                page.load(2)
                self.assertTrue(page.previous.isEnabled())
                self.assertTrue(page.next.isEnabled())
                getattr(self.s, operation).side_effect = ShiftError('shift_db_error')
                page.reload()
                self.assertEqual(page.rows, ())
                self.assertFalse(page.more)
                self.assertEqual(page.page, 0)
                self.assertFalse(page.previous.isEnabled())
                self.assertFalse(page.next.isEnabled())
                self.assertEqual(page.message.text(), tr('shift_db_error'))
                self.assertTrue(all(not button.isEnabled() for button in page.buttons.values()))
                getattr(self.s, operation).side_effect = None
                page.reload()
                self.assertEqual(self.s.list_shifts.call_args.kwargs['page'], 0)
                self.assertTrue(page.next.isEnabled())

    def test_no_active_employees_disables_save_and_explains_why(self):
        dialog = ShiftEditDialog(self.owner, self.s, ([], CHOICES[1]))
        self.addCleanup(dialog.close)
        self.assertFalse(dialog.save_button.isEnabled())
        self.assertEqual(dialog.error.text(), tr('shift_no_employees'))
        dialog.submit()
        self.s.save.assert_not_called()

    def test_missing_area_disables_save_and_employee_change_restores_it(self):
        choices = ([(13, 'Unmapped Employee', 'New position'), *CHOICES[0]], CHOICES[1])
        dialog = ShiftEditDialog(self.owner, self.s, choices)
        self.addCleanup(dialog.close)
        self.assertFalse(dialog.save_button.isEnabled())
        self.assertEqual(dialog.error.text(), tr('shift_no_areas'))
        dialog.submit()
        self.s.save.assert_not_called()
        dialog.employee.setCurrentIndex(dialog.employee.findData(12))
        self.assertTrue(dialog.save_button.isEnabled())
        self.assertEqual(dialog.error.text(), '')
        dialog.employee.setCurrentIndex(dialog.employee.findData(13))
        self.assertFalse(dialog.save_button.isEnabled())
        self.assertEqual(dialog.error.text(), tr('shift_no_areas'))
