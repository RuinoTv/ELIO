"""Owner-only scheduling with employee locks and half-open overnight intervals."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, time, datetime, timedelta
import psycopg
from database import queries as q
from database.connection import get_connection
from services.permissions import AuthorizationError, Permission, has_permission, require_permissions
SHIFT_TYPES = ('morning', 'day', 'evening', 'night')
SHIFT_STATUSES = ('scheduled', 'completed', 'absent', 'cancelled')

class ShiftError(Exception):
    """Safe localization key."""

@dataclass(frozen=True, slots=True)
class Shift:
    shift_id: int
    employee_id: int
    employee_name: str
    position: str
    scheduled_on: date
    start_time: time
    end_time: time
    kind: str
    area: str
    status: str
    notes: str | None

def interval(day, start, end):
    if type(day) is not date or any((type(t) is not time or t.tzinfo is not None for t in (start, end))) or start == end:
        raise ShiftError('shift_invalid')
    try:
        return (datetime.combine(day, start), datetime.combine(day, end) + timedelta(days=end < start))
    except OverflowError:
        raise ShiftError('shift_invalid') from None

def _id(value):
    if type(value) is not int or not 1 <= value <= 2147483647:
        raise ShiftError('shift_invalid')

class OwnerShiftService:

    def __init__(self, connection_factory=get_connection):
        self._connect = connection_factory

    @contextmanager
    def _authorized(self, actor, write=False):
        if not has_permission(actor, Permission.VIEW_OWNER_DASHBOARD) or actor.user_role != 'owner':
            raise AuthorizationError('Owner shift access denied')
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute('SET TRANSACTION ISOLATION LEVEL ' + ('READ COMMITTED' if write else 'REPEATABLE READ, READ ONLY'))
                permissions = (Permission.VIEW_OWNER_DASHBOARD,) + ((Permission.ACCESS_OWNER_SETTINGS,) if write else ())
                require_permissions(actor, permissions, cursor=cursor, lock_account=write)
                yield cursor
        except psycopg.Error as error:
            raise ShiftError('shift_stale' if error.sqlstate in ('40001', '40P01', '55P03') else 'shift_db_error') from None

    def list_shifts(self, *, actor, search='', status=None, kind=None, area=None, start=None, end=None, sort_by='date', descending=True, page=0):
        if not isinstance(search, str) or (status is not None and status not in SHIFT_STATUSES) or (kind is not None and kind not in SHIFT_TYPES) or (sort_by not in q.SHIFT_SORT_COLUMNS) or (type(page) is not int) or (page < 0) or (type(descending) is not bool) or (area is not None and (not isinstance(area, str) or len(area) > 50)) or any((d is not None and type(d) is not date for d in (start, end))) or (start is not None and end is not None and (start > end)):
            raise ShiftError('shift_invalid')
        with self._authorized(actor) as cursor:
            rows = q.list_owner_shifts(cursor, search=' '.join(search.split())[:120], status=status, kind=kind, area=area, start=start, end=end, sort_by=sort_by, descending=descending, page=page)
        return (tuple((Shift(*row) for row in rows[:30])), len(rows) > 30)

    def choices(self, *, actor):
        with self._authorized(actor) as cursor:
            return q.owner_shift_choices(cursor)

    def get_details(self, *, actor, shift_id):
        _id(shift_id)
        with self._authorized(actor) as cursor:
            row = q.get_owner_shift(cursor, shift_id)
        return Shift(*row) if row else None

    def save(self, *, actor, employee_id, scheduled_on, start_time, end_time, kind, area, notes='', shift_id=None):
        _id(employee_id)
        if shift_id is not None:
            _id(shift_id)
        start, end = interval(scheduled_on, start_time, end_time)
        if kind not in SHIFT_TYPES or not isinstance(area, str) or (not area.strip()) or (len(area) > 50) or (not isinstance(notes, str)) or (len(notes) > 10000) or ('\x00' in area + notes):
            raise ShiftError('shift_invalid')
        with self._authorized(actor, True) as cursor:
            original = q.get_owner_shift(cursor, shift_id) if shift_id else None
            if shift_id and original is None:
                raise ShiftError('shift_missing')
            states = {eid: q.lock_employee_for_account(cursor, eid) for eid in sorted({employee_id, original[1] if original else employee_id})}
            if shift_id:
                current = q.get_owner_shift(cursor, shift_id, lock=True)
                if current is None or current[1] != original[1]:
                    raise ShiftError('shift_stale')
                if current[9] != 'scheduled':
                    raise ShiftError('shift_transition_error')
            state = states[employee_id]
            if state is None or state['status_sotrudnika'] != 'active':
                raise ShiftError('shift_employee_error')
            if area not in q.shift_employee_areas(cursor, state['dolzhnost']):
                raise ShiftError('shift_area_error')
            if q.shift_has_overlap(cursor, employee_id, start, end, shift_id):
                raise ShiftError('shift_overlap')
            result = q.save_owner_shift(cursor, shift_id=shift_id, employee_id=employee_id, scheduled_on=scheduled_on, start_time=start_time, end_time=end_time, kind=kind, area=area, notes=notes.strip())
            if result is None:
                raise ShiftError('shift_stale')
            return result

    def transition(self, *, actor, shift_id, target):
        _id(shift_id)
        if target not in ('completed', 'absent', 'cancelled'):
            raise ShiftError('shift_transition_error')
        with self._authorized(actor, True) as cursor:
            original = q.get_owner_shift(cursor, shift_id)
            if original is None:
                raise ShiftError('shift_missing')
            q.lock_employee_for_account(cursor, original[1])
            row = q.get_owner_shift(cursor, shift_id, lock=True)
            if row is None or row[1] != original[1]:
                raise ShiftError('shift_stale')
            if row[9] != 'scheduled':
                raise ShiftError('shift_transition_error')
            if target == 'completed' and q.shift_has_overlap(cursor, row[1], *interval(row[4], row[5], row[6]), shift_id):
                raise ShiftError('shift_overlap')
            if not q.transition_owner_shift(cursor, shift_id, target):
                raise ShiftError('shift_stale')
