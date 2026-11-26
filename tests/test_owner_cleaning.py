"""Mocked Owner cleaning service, SQL, navigation and action regression checks."""

from dataclasses import replace
from datetime import date, time, timedelta
import os
import unittest
from unittest.mock import MagicMock, Mock, patch

import psycopg
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPlainTextEdit

from database import queries as q
from localization import tr
from services import owner_cleaning_service as cleaning
from services.auth_service import AuthService
from services.permissions import AuthorizationError, OWNER_PERMISSIONS, Permission, ROLE_PERMISSIONS
from services.sessions import AuthenticatedUser
from tests.session_fixtures import issue_session
from ui.owner.cleaning_page import CleaningEditDialog, CleaningTaskDialog, OwnerCleaningPage
from ui.owner.owner_dashboard import OwnerDashboardWidget


TODAY = date(2026, 11, 19)
OWNER = ("owner", None, True, None, None, False, 0)
ROOM = (3, "103", "Economy", 1, 2, 100, "cleaning")
TASK = cleaning.CleaningTask(7, 3, "103", 12, "Test", "Housekeeper", TODAY, None, None,
                             "regular", "scheduled", "Test note", "cleaning")
CHOICES = (((3, "103", "cleaning"),), ((12, "Housekeeper Test"), (13, "Other Employee")))


class OwnerCleaningServiceTests(unittest.TestCase):
    def setUp(self):
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = OWNER
        self.connect = Mock(return_value=self.connection)
        self.service = cleaning.OwnerCleaningService(self.connect)
        self.employee = self.enterContext(patch.object(q, "lock_employee_for_account", return_value={
            "dolzhnost": "Housekeeper", "status_sotrudnika": "active",
        }))
        self.room = self.enterContext(patch.object(q, "get_reservation_room", return_value=ROOM))
        self.ref = self.enterContext(patch.object(q, "cleaning_task_reference", return_value=(3, 12)))
        self.task = self.enterContext(patch.object(q, "lock_owner_cleaning", return_value=(3, 12, "scheduled", TODAY)))
        self.jobs = self.enterContext(patch.object(q, "owner_open_cleaning_tasks", return_value=[(7,)]))
        self.conflict = self.enterContext(patch.object(q, "room_has_current_reservation", return_value=False))
        self.today = self.enterContext(patch.object(q, "owner_cleaning_today", return_value=TODAY))
        self.update = self.enterContext(patch.object(q, "transition_owner_cleaning", return_value=True))
        self.available = self.enterContext(patch.object(q, "make_cleaned_room_available", return_value=True))
        self.room_update = self.enterContext(patch.object(q, "update_room_transition", return_value=True))

    def create(self, actor=None, **kwargs):
        return self.service.create_task(actor=actor or self.owner, room_id=3, employee_id=12,
                                        scheduled_on=TODAY, kind="regular", **kwargs)

    def operations(self, actor):
        return (
            lambda: self.service.list_tasks(actor=actor),
            lambda: self.service.get_details(actor=actor, task_id=7),
            lambda: self.service.choices(actor=actor),
            lambda: self.service.create_task(actor=actor, room_id=3, employee_id=12, scheduled_on=TODAY, kind="regular"),
            lambda: self.service.assign(actor=actor, task_id=7, employee_id=13),
            lambda: self.service.transition(actor=actor, task_id=7, target="cancelled"),
        )

    def test_all_operations_reject_employee_admin_forged_pending_and_revoked_sessions(self):
        revoked = issue_session(self, 4, "revoked", "owner", None)
        AuthService.logout(revoked)
        for actor in (None, object(), AuthenticatedUser(1, "owner", "owner", None), replace(self.owner), revoked,
                      issue_session(self, 2, "reception", "employee", 17),
                      issue_session(self, 3, "admin", "admin", 19),
                      issue_session(self, 5, "pending", "owner", None, pending=True)):
            for operation in self.operations(actor):
                with self.subTest(actor=actor), self.assertRaises(AuthorizationError):
                    operation()
        self.connect.assert_not_called()

    def test_all_operations_revalidate_database_state(self):
        for state in (None, ("owner", None, False, None, None, False, 0),
                      ("owner", None, True, None, None, True, 0),
                      ("owner", None, True, None, None, False, 1),
                      ("employee", 17, True, "Receptionist", "active", False, 0)):
            for index in range(6):
                actor = issue_session(self, 1, "owner", "owner", None)
                self.cursor.fetchone.return_value = state
                with self.subTest(state=state, operation=index), self.assertRaises(AuthorizationError):
                    self.operations(actor)[index]()
                self.cursor.fetchone.return_value = OWNER
                with self.assertRaises(AuthorizationError):
                    self.operations(actor)[index]()

    def test_permissions_enforced_for_reads_and_writes(self):
        for permission, index in ((Permission.VIEW_OWNER_DASHBOARD, 0), (Permission.VIEW_ROOMS, 0),
                                  (Permission.COMPLETE_CLEANING, 3), (Permission.VIEW_BOOKINGS, 5)):
            with self.subTest(permission=permission), patch.dict(ROLE_PERMISSIONS, owner=OWNER_PERMISSIONS - {permission}), \
                    self.assertRaises(AuthorizationError):
                self.operations(self.owner)[index]()

    def test_listing_filters_sorts_paginates_and_maps_real_query_results(self):
        from dataclasses import astuple
        self.cursor.fetchall.return_value = [astuple(TASK)] * 31
        tasks, more = self.service.list_tasks(actor=self.owner, search="  Housekeeper   Test ", status="scheduled",
            kind="regular", start=TODAY, end=TODAY, room_id=3, sort_by="employee", descending=False, page=2)
        self.assertEqual((len(tasks), tasks[0], more), (30, TASK, True))
        sql, params = self.cursor.execute.call_args.args
        self.assertIn("ORDER BY lower(concat_ws(' ', e.familiya, e.imya)) ASC", sql)
        self.assertEqual(params, ("Housekeeper Test", *( ["%Housekeeper Test%"] * 3), "scheduled", "scheduled",
                                  "regular", "regular", TODAY, TODAY, TODAY, TODAY, 3, 3, 31, 60))
        self.assertIn("READ ONLY", self.cursor.execute.call_args_list[0].args[0])

    def test_search_wildcards_are_literal_and_sql_values_bound(self):
        self.cursor.fetchall.return_value = []
        self.service.list_tasks(actor=self.owner, search="x!'_%")
        sql, params = self.cursor.execute.call_args.args
        self.assertNotIn("x!'_%", sql)
        self.assertEqual(params[1:4], ("%x!!'!_!%%",) * 3)

    def test_sort_and_filter_allowlists(self):
        for kwargs in ({"sort_by": "date;DROP TABLE rooms"}, {"status": "fake"}, {"kind": "fake"},
                       {"page": -1}, {"page": True}, {"descending": "DESC"}, {"start": "today"},
                       {"start": TODAY, "end": TODAY - timedelta(days=1)}, {"room_id": True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(cleaning.OwnerCleaningError):
                self.service.list_tasks(actor=self.owner, **kwargs)
        self.connect.assert_not_called()

    def test_empty_details_and_choices_use_existing_postgres_fields(self):
        from dataclasses import astuple
        self.cursor.fetchall.return_value = []
        self.assertEqual(self.service.list_tasks(actor=self.owner), ((), False))
        self.cursor.fetchone.side_effect = [OWNER, astuple(TASK)]
        self.assertEqual(self.service.get_details(actor=self.owner, task_id=7), TASK)
        self.cursor.fetchone.side_effect = [OWNER, None]
        self.assertIsNone(self.service.get_details(actor=self.owner, task_id=7))
        self.cursor.fetchone.side_effect = None
        self.cursor.fetchone.return_value = OWNER
        self.cursor.fetchall.side_effect = [list(CHOICES[0]), list(CHOICES[1])]
        self.assertEqual(self.service.choices(actor=self.owner), CHOICES)
        self.assertIn("dolzhnost='Housekeeper' AND status_sotrudnika='active'", self.cursor.execute.call_args.args[0])

    def test_creation_locks_and_revalidates_employee_and_room_without_changing_room(self):
        self.jobs.return_value = []
        with patch.object(q, "insert_owner_cleaning", return_value=7) as insert:
            self.assertEqual(self.create(start_time=time(11, 0), notes=" note "), 7)
        self.employee.assert_called_once_with(self.cursor, 12, shared=True)
        self.room.assert_called_once_with(self.cursor, 3, lock=True)
        self.jobs.assert_called_once_with(self.cursor, 3)
        insert.assert_called_once_with(self.cursor, room_id=3, employee_id=12, scheduled_on=TODAY,
                                       kind="regular", start_time=time(11), notes="note", actor_id=1)
        self.assertIn("FOR SHARE OF u", self.cursor.execute.call_args_list[1].args[0])
        self.room_update.assert_not_called()
        self.available.assert_not_called()
        self.connection.__exit__.assert_called_once_with(None, None, None)

    def test_active_housekeeper_is_the_only_eligible_assignment(self):
        for state in (None, {"dolzhnost": "Receptionist", "status_sotrudnika": "active"},
                      {"dolzhnost": "Housekeeping Supervisor", "status_sotrudnika": "active"},
                      *({"dolzhnost": "Housekeeper", "status_sotrudnika": value}
                        for value in ("on_leave", "probation", "dismissed"))):
            self.employee.return_value = state
            for operation in (self.create, lambda: self.service.assign(actor=self.owner, task_id=7, employee_id=13),
                              lambda: self.service.transition(actor=self.owner, task_id=7, target="in_progress")):
                with self.subTest(state=state), self.assertRaisesRegex(cleaning.OwnerCleaningError, "employee_error"):
                    operation()
        self.room.assert_not_called()

    def test_creation_rejects_open_tasks_missing_room_and_invalid_fields(self):
        with self.assertRaisesRegex(cleaning.OwnerCleaningError, "open_task"):
            self.create()
        self.jobs.return_value = []
        self.room.return_value = None
        with self.assertRaisesRegex(cleaning.OwnerCleaningError, "missing"):
            self.create()
        for kwargs in ({"room_id": True}, {"employee_id": 0}, {"scheduled_on": "today"}, {"kind": "fake"},
                       {"start_time": "11:00"}, {"notes": "\x00"}, {"notes": "x" * 10001}):
            values = dict(actor=self.owner, room_id=3, employee_id=12, scheduled_on=TODAY, kind="regular") | kwargs
            with self.subTest(kwargs=kwargs), self.assertRaises(cleaning.OwnerCleaningError):
                self.service.create_task(**values)

    def test_assignment_is_scheduled_only_and_uses_room_before_task_lock(self):
        calls = Mock()
        calls.attach_mock(self.room, "room")
        calls.attach_mock(self.task, "task")
        with patch.object(q, "assign_owner_cleaning", return_value=True) as assign:
            self.service.assign(actor=self.owner, task_id=7, employee_id=13)
            assign.assert_called_once_with(self.cursor, 7, 13, 1)
        self.assertEqual([call[0] for call in calls.mock_calls], ["room", "task"])
        for status in ("in_progress", "completed", "cancelled"):
            self.task.return_value = (3, 12, status, TODAY)
            with self.assertRaisesRegex(cleaning.OwnerCleaningError, "transition_error"):
                self.service.assign(actor=self.owner, task_id=7, employee_id=13)

    def test_start_updates_task_and_room_atomically(self):
        self.room.return_value = (*ROOM[:-1], "available")
        self.service.transition(actor=self.owner, task_id=7, target="in_progress")
        self.update.assert_called_once_with(self.cursor, 7, "scheduled", "in_progress", 1)
        self.room_update.assert_called_once_with(self.cursor, 3, "available", "cleaning")
        self.available.assert_not_called()

    def test_completion_keeps_assignment_and_checks_conflicts_before_available(self):
        self.task.return_value = (3, 12, "in_progress", TODAY)
        self.service.transition(actor=self.owner, task_id=7, target="completed")
        self.update.assert_called_once_with(self.cursor, 7, "in_progress", "completed", 1)
        self.available.assert_called_once_with(self.cursor, 3)
        self.employee.assert_not_called()

    def test_cancellation_never_changes_room_or_checks_reservations(self):
        self.room.return_value = (*ROOM[:-1], "occupied")
        self.conflict.return_value = True
        self.service.transition(actor=self.owner, task_id=7, target="cancelled")
        self.update.assert_called_once_with(self.cursor, 7, "scheduled", "cancelled", 1)
        self.available.assert_not_called()
        self.room_update.assert_not_called()
        self.conflict.assert_not_called()

    def test_invalid_and_repeated_status_transitions(self):
        for source in cleaning.CLEANING_STATUSES:
            self.task.return_value = (3, 12, source, TODAY)
            for target in cleaning.CLEANING_STATUSES:
                if (source, target) in (("scheduled", "in_progress"), ("scheduled", "cancelled"), ("in_progress", "completed")):
                    continue
                with self.subTest(source=source, target=target), self.assertRaises(cleaning.OwnerCleaningError):
                    self.service.transition(actor=self.owner, task_id=7, target=target)
        self.update.assert_not_called()

    def test_future_dates_room_state_active_bookings_and_other_jobs_block_transitions(self):
        for target, source in (("in_progress", "scheduled"), ("completed", "in_progress")):
            self.task.return_value = (3, 12, source, TODAY + timedelta(days=1))
            with self.assertRaisesRegex(cleaning.OwnerCleaningError, "future"):
                self.service.transition(actor=self.owner, task_id=7, target=target)
            self.task.return_value = (3, 12, source, TODAY)
            for state in ("occupied", "maintenance", "reserved"):
                self.room.return_value = (*ROOM[:-1], state)
                with self.assertRaisesRegex(cleaning.OwnerCleaningError, "room_conflict"):
                    self.service.transition(actor=self.owner, task_id=7, target=target)
            self.room.return_value = ROOM
            self.conflict.return_value = True
            with self.assertRaisesRegex(cleaning.OwnerCleaningError, "room_conflict"):
                self.service.transition(actor=self.owner, task_id=7, target=target)
            self.conflict.return_value = False
            self.jobs.return_value = [(7,), (8,)]
            with self.assertRaisesRegex(cleaning.OwnerCleaningError, "open_task"):
                self.service.transition(actor=self.owner, task_id=7, target=target)
            self.jobs.return_value = [(7,)]
        self.update.assert_not_called()

    def test_missing_or_concurrently_changed_task_is_rejected(self):
        for reference, task in ((None, None), ((3, 12), None), ((3, 12), (4, 12, "scheduled", TODAY)),
                                ((3, 12), (3, 13, "scheduled", TODAY))):
            self.ref.return_value, self.task.return_value = reference, task
            with self.subTest(reference=reference, task=task), self.assertRaises(cleaning.OwnerCleaningError):
                self.service.transition(actor=self.owner, task_id=7, target="cancelled")
        self.update.assert_not_called()

    def test_failed_room_update_rolls_back_task_change(self):
        for target, source in (("in_progress", "scheduled"), ("completed", "in_progress")):
            self.task.return_value = (3, 12, source, TODAY)
            self.room.return_value = (*ROOM[:-1], "available" if target == "in_progress" else "cleaning")
            self.room_update.return_value = self.available.return_value = False
            with self.assertRaisesRegex(cleaning.OwnerCleaningError, "stale"):
                self.service.transition(actor=self.owner, task_id=7, target=target)
            self.assertIs(self.connection.__exit__.call_args.args[0], cleaning.OwnerCleaningError)

    def test_database_errors_are_safe_and_lock_timeout_is_understandable(self):
        self.connect.side_effect = psycopg.OperationalError("private")
        for operation in self.operations(self.owner):
            with self.assertRaisesRegex(cleaning.OwnerCleaningError, "^owner_cleaning_db_error$") as error:
                operation()
            self.assertTrue(error.exception.__suppress_context__)
        self.connect.side_effect = psycopg.errors.LockNotAvailable("private")
        with self.assertRaisesRegex(cleaning.OwnerCleaningError, "stale"):
            self.service.transition(actor=self.owner, task_id=7, target="cancelled")

    def test_write_queries_use_parameters_and_owner_specific_history(self):
        q.insert_owner_cleaning(self.cursor, room_id=3, employee_id=12, scheduled_on=TODAY,
                               kind="regular", start_time=None, notes="note';--", actor_id=1)
        sql, params = self.cursor.execute.call_args.args
        self.assertNotIn("note';--", sql)
        self.assertIn("note';--", params)
        self.assertIn("Owner", params[-1])
        # Other write helpers are patched in this class; inspect the real assignment helper.
        q.assign_owner_cleaning(self.cursor, 7, 13, 1)
        sql, params = self.cursor.execute.call_args.args
        self.assertIn("sotrudnik_id::text", sql)
        self.assertEqual(params[-1], 7)


class OwnerCleaningUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.service = Mock()
        self.service.list_tasks.return_value = ((TASK,), False)
        self.service.get_details.return_value = TASK
        self.service.choices.return_value = CHOICES

    def page(self):
        page = OwnerCleaningPage(self.owner, self.service)
        self.addCleanup(page.close)
        return page

    def test_owner_navigation_and_revocation(self):
        shell = OwnerDashboardWidget(self.owner)
        self.addCleanup(shell.close)
        page = shell._pages["cleaning"]
        self.assertIsInstance(page, OwnerCleaningPage)
        self.assertIsInstance(page.service, cleaning.OwnerCleaningService)
        with patch.object(page.service, "list_tasks", return_value=((), False)) as load:
            shell._nav_buttons["cleaning"].click()
            load.assert_called_once()
            self.assertIs(shell.page_stack.currentWidget(), page)
        revoked = Mock()
        shell.access_revoked.connect(revoked)
        page.access_revoked.emit()
        revoked.assert_called_once()

    def test_loading_filters_pagination_sort_and_task_details(self):
        page = self.page()

        def load(**kwargs):
            self.assertEqual(page.message.text(), tr("owner_section_loading"))
            self.assertFalse(page.table.isEnabled())
            return (TASK,), True

        self.service.list_tasks.side_effect = load
        page.search.setText("103")
        page.status.setCurrentIndex(page.status.findData("scheduled"))
        page.kind.setCurrentIndex(page.kind.findData("regular"))
        page.use_dates.setChecked(True)
        page.apply_filters()
        self.assertTrue(page.table.isEnabled())
        self.assertEqual(page.table.item(0, 2).text(), TASK.employee_name)
        self.assertEqual(self.service.list_tasks.call_args.kwargs["status"], "scheduled")
        self.assertIsInstance(self.service.list_tasks.call_args.kwargs["start"], date)
        page.next.click()
        self.assertEqual(self.service.list_tasks.call_args.kwargs["page"], 1)
        page.sort_by_column(1)
        self.assertEqual(self.service.list_tasks.call_args.kwargs["sort_by"], "room")
        self.assertFalse(self.service.list_tasks.call_args.kwargs["descending"])
        page.table.selectRow(0)
        with patch("ui.owner.cleaning_page.CleaningTaskDialog") as dialog:
            page.open_details()
            dialog.assert_called_once_with(TASK, page)

    def test_status_actions_require_confirmation_and_refresh(self):
        page = self.page()
        page.reload()
        page.table.selectRow(0)
        self.assertTrue(page.action_buttons["in_progress"].isEnabled())
        self.assertFalse(page.action_buttons["completed"].isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            page.change_status("in_progress")
        self.service.transition.assert_not_called()
        self.service.list_tasks.reset_mock()
        self.service.list_tasks.return_value = ((replace(TASK, status="in_progress"),), False)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            page.change_status("in_progress")
        self.service.transition.assert_called_once_with(actor=self.owner, task_id=7, target="in_progress")
        self.service.list_tasks.assert_called_once()
        self.assertEqual(page.message.text(), tr("owner_cleaning_updated"))
        page.table.selectRow(0)
        self.assertFalse(page.assign_button.isEnabled())
        self.assertFalse(page.action_buttons["in_progress"].isEnabled())
        self.assertTrue(page.action_buttons["completed"].isEnabled())

    def test_creation_and_assignment_reuse_eligible_choices_and_refresh(self):
        page = self.page()
        with patch("ui.owner.cleaning_page.CleaningEditDialog") as dialog:
            dialog.return_value.exec.return_value = QDialog.DialogCode.Accepted
            dialog.return_value.task_id = 7
            page.create_button.click()
            self.service.choices.assert_called_once_with(actor=self.owner)
            self.service.list_tasks.assert_called_once()
            self.assertEqual(page.message.text(), tr("owner_cleaning_created", task_id=7))
            page.table.selectRow(0)
            page.assign_button.click()
            self.assertEqual(dialog.call_args.args[-1], TASK)
            self.assertEqual(page.message.text(), tr("owner_cleaning_assigned"))

    def test_form_validates_submission_and_prevents_repeated_creation(self):
        dialog = CleaningEditDialog(self.owner, self.service, CHOICES)
        self.addCleanup(dialog.close)
        dialog.notes.setPlainText("Test notes")
        self.service.create_task.return_value = 7
        dialog.submit()
        dialog.submit()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.service.create_task.assert_called_once()
        self.assertEqual(self.service.create_task.call_args.kwargs["notes"], "Test notes")
        self.assertIsNone(self.service.create_task.call_args.kwargs["start_time"])

    def test_form_errors_and_no_eligible_employees(self):
        dialog = CleaningEditDialog(self.owner, self.service, (CHOICES[0], ()))
        self.addCleanup(dialog.close)
        self.assertFalse(dialog.save.isEnabled())
        self.assertEqual(dialog.error.text(), tr("owner_cleaning_no_choices"))
        assignment = CleaningEditDialog(self.owner, self.service, CHOICES, task=TASK)
        self.addCleanup(assignment.close)
        self.service.assign.side_effect = cleaning.OwnerCleaningError("owner_cleaning_employee_error")
        assignment.submit()
        self.assertEqual(assignment.error.text(), tr("owner_cleaning_employee_error"))
        self.assertTrue(assignment.save.isEnabled())

    def test_empty_errors_and_revoked_access(self):
        page = self.page()
        self.service.list_tasks.return_value = ((), False)
        page.reload()
        self.assertEqual(page.message.text(), tr("owner_cleaning_empty"))
        self.service.list_tasks.side_effect = cleaning.OwnerCleaningError("owner_cleaning_db_error")
        page.reload()
        self.assertEqual(page.message.text(), tr("owner_cleaning_db_error"))
        self.assertTrue(page.table.isEnabled())
        revoked = Mock()
        page.access_revoked.connect(revoked)
        self.service.list_tasks.side_effect = AuthorizationError()
        page.reload()
        revoked.assert_called_once()

    def test_history_uses_room_id_and_includes_all_statuses(self):
        page = self.page()
        page.reload()
        page.table.selectRow(0)
        self.service.list_tasks.reset_mock()
        with patch.object(QDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            page.open_history()
        params = self.service.list_tasks.call_args.kwargs
        self.assertEqual(params["room_id"], 3)
        self.assertIsNone(params["status"])
        self.assertIsNone(params["start"])

    def test_dialog_keeps_full_notes_and_localization_keys_exist(self):
        dialog = CleaningTaskDialog(replace(TASK, notes="long note\nOwner action"))
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.findChild(QPlainTextEdit).toPlainText(), "long note\nOwner action")
        import ast
        from pathlib import Path
        source = Path(__file__).resolve().parents[1] / "ui" / "owner" / "cleaning_page.py"
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr":
                if node.args and isinstance(node.args[0], ast.Constant):
                    self.assertTrue(tr(node.args[0].value, room="103", task_id=7, action="test", number=1, left="103", right="test"))
        for status in cleaning.CLEANING_STATUSES:
            self.assertTrue(tr("owner_cleaning_status_" + status))
        for kind in cleaning.CLEANING_TYPES:
            self.assertTrue(tr("owner_cleaning_type_" + kind))

    def test_cleaning_toolbar_fits_existing_owner_window_size(self):
        from ui.theme import apply_theme
        apply_theme(self.app)
        shell = OwnerDashboardWidget(self.owner)
        self.addCleanup(shell.close)
        shell.resize(1440, 900)
        shell.show()
        self.app.processEvents()
        self.assertLessEqual(shell.minimumSizeHint().width(), 1440)
        self.assertEqual(shell.width(), 1440)
        self.assertLessEqual(shell._pages["cleaning"].minimumSizeHint().width(), 1195)
