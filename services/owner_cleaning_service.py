"""Owner cleaning management; all writes serialize on the room before its tasks."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, time

import psycopg

from database.connection import get_connection
from database import queries as q
from services.permissions import AuthorizationError, Permission, has_permission, require_permissions


CLEANING_STATUSES = ("scheduled", "in_progress", "completed", "cancelled")
CLEANING_TYPES = ("regular", "checkout", "deep_cleaning")
PAGE_SIZE = 30


class OwnerCleaningError(Exception):
    """A safe localization key, without raw database diagnostics."""


@dataclass(frozen=True, slots=True)
class CleaningTask:
    task_id: int
    room_id: int
    room_number: str
    employee_id: int
    first_name: str
    last_name: str
    scheduled_on: date
    start_time: time | None
    end_time: time | None
    kind: str
    status: str
    notes: str | None
    room_status: str

    @property
    def employee_name(self):
        return f"{self.last_name} {self.first_name}"


def _id(value):
    if type(value) is not int or not 1 <= value <= 2_147_483_647:
        raise OwnerCleaningError("owner_cleaning_invalid")


class OwnerCleaningService:
    def __init__(self, connection_factory=get_connection):
        self._connect = connection_factory

    @contextmanager
    def _authorized(self, actor, *, write=False):
        if not has_permission(actor, Permission.VIEW_OWNER_DASHBOARD) or actor.user_role != "owner":
            raise AuthorizationError("Owner cleaning access denied")
        permissions = (Permission.VIEW_OWNER_DASHBOARD, Permission.VIEW_ROOMS)
        if write:
            permissions += (Permission.COMPLETE_CLEANING, Permission.VIEW_BOOKINGS)
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL " + (
                    "READ COMMITTED" if write else "REPEATABLE READ, READ ONLY"
                ))
                require_permissions(actor, permissions, cursor=cursor, lock_account=write)
                yield cursor
        except psycopg.Error as error:
            key = "owner_cleaning_stale" if error.sqlstate in ("40001", "40P01", "55P03") else "owner_cleaning_db_error"
            raise OwnerCleaningError(key) from None

    def list_tasks(self, *, actor, search="", status=None, kind=None, start=None, end=None,
                   room_id=None, sort_by="date", descending=True, page=0):
        if (status is not None and status not in CLEANING_STATUSES
                or kind is not None and kind not in CLEANING_TYPES
                or sort_by not in q.CLEANING_SORT_COLUMNS
                or type(descending) is not bool or type(page) is not int or page < 0
                or not isinstance(search, str)
                or any(value is not None and type(value) is not date for value in (start, end))
                or start is not None and end is not None and start > end):
            raise OwnerCleaningError("owner_cleaning_filter_error")
        if room_id is not None:
            _id(room_id)
        with self._authorized(actor) as cursor:
            rows = q.list_owner_cleaning(
                cursor, search=" ".join(search.split())[:120], status=status, kind=kind,
                start=start, end=end, room_id=room_id, sort_by=sort_by, descending=descending,
                limit=PAGE_SIZE + 1, offset=page * PAGE_SIZE,
            )
        return tuple(CleaningTask(*row) for row in rows[:PAGE_SIZE]), len(rows) > PAGE_SIZE

    def get_details(self, *, actor, task_id):
        _id(task_id)
        with self._authorized(actor) as cursor:
            row = q.get_owner_cleaning(cursor, task_id)
        return CleaningTask(*row) if row is not None else None

    def choices(self, *, actor):
        with self._authorized(actor) as cursor:
            rooms, employees = q.owner_cleaning_choices(cursor)
        return tuple(rooms), tuple(employees)

    @staticmethod
    def _eligible(cursor, employee_id):
        state = q.lock_employee_for_account(cursor, employee_id, shared=True)
        if state is None or state["dolzhnost"] != "Housekeeper" or state["status_sotrudnika"] != "active":
            raise OwnerCleaningError("owner_cleaning_employee_error")

    def create_task(self, *, actor, room_id, employee_id, scheduled_on, kind, start_time=None, notes=""):
        _id(room_id)
        _id(employee_id)
        if (type(scheduled_on) is not date or kind not in CLEANING_TYPES
                or start_time is not None and (type(start_time) is not time or start_time.tzinfo is not None)
                or not isinstance(notes, str) or "\x00" in notes or len(notes) > 10000):
            raise OwnerCleaningError("owner_cleaning_invalid")
        with self._authorized(actor, write=True) as cursor:
            self._eligible(cursor, employee_id)
            room = q.get_reservation_room(cursor, room_id, lock=True)
            if room is None:
                raise OwnerCleaningError("owner_cleaning_missing")
            if q.owner_open_cleaning_tasks(cursor, room_id):
                raise OwnerCleaningError("owner_cleaning_open_task")
            return q.insert_owner_cleaning(
                cursor, room_id=room_id, employee_id=employee_id, scheduled_on=scheduled_on,
                kind=kind, start_time=start_time, notes=notes.strip(), actor_id=actor.user_id,
            )

    def _lock_task(self, cursor, task_id, reference):
        # The initial lookup is intentionally unlocked: always room -> task, like Reception.
        room = q.get_reservation_room(cursor, reference[0], lock=True)
        task = q.lock_owner_cleaning(cursor, task_id)
        if room is None or task is None:
            raise OwnerCleaningError("owner_cleaning_missing")
        if task[:2] != reference:
            raise OwnerCleaningError("owner_cleaning_stale")
        return room, task

    def assign(self, *, actor, task_id, employee_id):
        _id(task_id)
        _id(employee_id)
        with self._authorized(actor, write=True) as cursor:
            self._eligible(cursor, employee_id)
            reference = q.cleaning_task_reference(cursor, task_id)
            if reference is None:
                raise OwnerCleaningError("owner_cleaning_missing")
            _, task = self._lock_task(cursor, task_id, reference)
            if task[2] != "scheduled":
                raise OwnerCleaningError("owner_cleaning_transition_error")
            if not q.assign_owner_cleaning(cursor, task_id, employee_id, actor.user_id):
                raise OwnerCleaningError("owner_cleaning_stale")

    def transition(self, *, actor, task_id, target):
        _id(task_id)
        expected = {"in_progress": "scheduled", "cancelled": "scheduled", "completed": "in_progress"}.get(target)
        if expected is None:
            raise OwnerCleaningError("owner_cleaning_transition_error")
        with self._authorized(actor, write=True) as cursor:
            reference = q.cleaning_task_reference(cursor, task_id)
            if reference is None:
                raise OwnerCleaningError("owner_cleaning_missing")
            if target == "in_progress":
                self._eligible(cursor, reference[1])
            room, task = self._lock_task(cursor, task_id, reference)
            if task[2] != expected:
                raise OwnerCleaningError("owner_cleaning_transition_error")
            if target != "cancelled":
                if task[3] > q.owner_cleaning_today(cursor):
                    raise OwnerCleaningError("owner_cleaning_future")
                valid_states = ("available", "cleaning") if target == "in_progress" else ("cleaning",)
                if room[6] not in valid_states or q.room_has_current_reservation(cursor, reference[0]):
                    raise OwnerCleaningError("owner_cleaning_room_conflict")
                if any(row[0] != task_id for row in q.owner_open_cleaning_tasks(cursor, reference[0])):
                    raise OwnerCleaningError("owner_cleaning_open_task")
            if not q.transition_owner_cleaning(cursor, task_id, expected, target, actor.user_id):
                raise OwnerCleaningError("owner_cleaning_stale")
            if target == "completed":
                if not q.make_cleaned_room_available(cursor, reference[0]):
                    raise OwnerCleaningError("owner_cleaning_stale")
            elif target == "in_progress" and room[6] != "cleaning":
                if not q.update_room_transition(cursor, reference[0], room[6], "cleaning"):
                    raise OwnerCleaningError("owner_cleaning_stale")
