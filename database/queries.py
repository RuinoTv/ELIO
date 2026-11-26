"""Internal parameterized data access.

Application callers must use authorized services for protected operations.
These helpers execute SQL using the supplied cursor and do not authorize users.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

SHIFT_SORT_COLUMNS = {"id": "s.smena_id", "employee": "e.familiya", "date": "s.data_smeny",
                      "start": "s.vremya_nachala", "type": "s.tip_smeny", "status": "s.status_smeny"}
_SHIFT_COLUMNS = """s.smena_id,s.sotrudnik_id,concat_ws(' ',e.familiya,e.imya),e.dolzhnost,
 s.data_smeny,s.vremya_nachala,s.vremya_okonchaniya,s.tip_smeny,s.rabochaya_zona,s.status_smeny,s.primechaniya"""

def list_owner_shifts(cursor, *, search, status, kind, area, start, end, sort_by, descending, page):
    pattern = '%' + search.replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
    column = SHIFT_SORT_COLUMNS[sort_by]
    direction = 'DESC' if descending else 'ASC'
    cursor.execute(f"""SELECT {_SHIFT_COLUMNS} FROM work_shifts s JOIN employees e USING(sotrudnik_id)
      WHERE (concat_ws(' ',e.familiya,e.imya) ILIKE %s ESCAPE '!'
       OR concat_ws(' ',e.imya,e.familiya) ILIKE %s ESCAPE '!')
      AND (%s::text IS NULL OR s.status_smeny=%s) AND (%s::text IS NULL OR s.tip_smeny=%s)
      AND (%s::text IS NULL OR s.rabochaya_zona=%s)
      AND (%s::date IS NULL OR s.data_smeny >= %s) AND (%s::date IS NULL OR s.data_smeny <= %s)
      ORDER BY {column} {direction},s.smena_id {direction} LIMIT %s OFFSET %s""",
      (pattern,pattern,status,status,kind,kind,area,area,start,start,end,end,31,page*30))
    return cursor.fetchall()

def get_owner_shift(cursor, shift_id, *, lock=False):
    cursor.execute(f"""SELECT {_SHIFT_COLUMNS} FROM work_shifts s JOIN employees e USING(sotrudnik_id)
      WHERE s.smena_id=%s""" + (' FOR UPDATE OF s' if lock else ''), (shift_id,))
    return cursor.fetchone()

def owner_shift_choices(cursor):
    cursor.execute("""SELECT sotrudnik_id,concat_ws(' ',familiya,imya),dolzhnost FROM employees
      WHERE status_sotrudnika='active' ORDER BY familiya,imya,sotrudnik_id""")
    employees = cursor.fetchall()
    cursor.execute("""SELECT DISTINCT e.dolzhnost,s.rabochaya_zona FROM work_shifts s
      JOIN employees e USING(sotrudnik_id) ORDER BY 1,2""")
    return employees,cursor.fetchall()

def shift_employee_areas(cursor, position):
    cursor.execute("""SELECT DISTINCT s.rabochaya_zona FROM work_shifts s JOIN employees e USING(sotrudnik_id)
      WHERE e.dolzhnost=%s""", (position,))
    return {row[0] for row in cursor.fetchall()}

def shift_has_overlap(cursor, employee_id, start, end, exclude_id=None):
    cursor.execute("""SELECT EXISTS(SELECT 1 FROM work_shifts WHERE sotrudnik_id=%s
      AND status_smeny IN ('scheduled','completed') AND (%s::integer IS NULL OR smena_id<>%s)
      AND data_smeny+vremya_nachala < %s
      AND data_smeny+vremya_okonchaniya + CASE WHEN vremya_okonchaniya<vremya_nachala
          THEN interval '1 day' ELSE interval '0 day' END > %s)""",
      (employee_id,exclude_id,exclude_id,end,start))
    return cursor.fetchone()[0]

def save_owner_shift(cursor, *, shift_id, employee_id, scheduled_on, start_time, end_time, kind, area, notes):
    values=(employee_id,scheduled_on,start_time,end_time,kind,area,notes)
    if shift_id is None:
        cursor.execute("""INSERT INTO work_shifts(sotrudnik_id,data_smeny,vremya_nachala,vremya_okonchaniya,
          tip_smeny,rabochaya_zona,primechaniya,status_smeny) VALUES (%s,%s,%s,%s,%s,%s,%s,'scheduled') RETURNING smena_id""",values)
        return cursor.fetchone()[0]
    cursor.execute("""UPDATE work_shifts SET sotrudnik_id=%s,data_smeny=%s,vremya_nachala=%s,
      vremya_okonchaniya=%s,tip_smeny=%s,rabochaya_zona=%s,primechaniya=%s
      WHERE smena_id=%s AND status_smeny='scheduled' RETURNING smena_id""",(*values,shift_id))
    row=cursor.fetchone()
    return row[0] if row else None

def transition_owner_shift(cursor, shift_id, target):
    cursor.execute("UPDATE work_shifts SET status_smeny=%s WHERE smena_id=%s AND status_smeny='scheduled'",(target,shift_id))
    return cursor.rowcount==1


CLEANING_SORT_COLUMNS = {
    "id": "c.uborka_id", "room": "r.nomer_komnaty",
    "employee": "lower(concat_ws(' ', e.familiya, e.imya))",
    "date": "c.data_uborki", "start": "c.vremya_nachala",
    "end": "c.vremya_okonchaniya", "type": "c.tip_uborki", "status": "c.status_uborki",
}
_CLEANING_COLUMNS = """c.uborka_id, c.komnata_id, r.nomer_komnaty, c.sotrudnik_id,
    e.imya, e.familiya, c.data_uborki, c.vremya_nachala, c.vremya_okonchaniya,
    c.tip_uborki, c.status_uborki, c.primechaniya, r.status"""


def list_owner_cleaning(cursor, *, search, status, kind, start, end, room_id,
                        sort_by, descending, limit, offset):
    column = CLEANING_SORT_COLUMNS[sort_by]
    direction = "DESC" if descending else "ASC"
    pattern = "%" + search.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
    cursor.execute(
        f"""SELECT {_CLEANING_COLUMNS} FROM public.room_cleaning c
        JOIN public.rooms r ON r.komnata_id=c.komnata_id
        JOIN public.employees e ON e.sotrudnik_id=c.sotrudnik_id
        WHERE (%s='' OR r.nomer_komnaty ILIKE %s ESCAPE '!'
          OR concat_ws(' ',e.familiya,e.imya) ILIKE %s ESCAPE '!'
          OR concat_ws(' ',e.imya,e.familiya) ILIKE %s ESCAPE '!')
        AND (%s::text IS NULL OR c.status_uborki=%s)
        AND (%s::text IS NULL OR c.tip_uborki=%s)
        AND (%s::date IS NULL OR c.data_uborki >= %s)
        AND (%s::date IS NULL OR c.data_uborki <= %s)
        AND (%s::integer IS NULL OR c.komnata_id=%s)
        ORDER BY {column} {direction} NULLS LAST, c.uborka_id {direction}
        LIMIT %s OFFSET %s""",
        (search, pattern, pattern, pattern, status, status, kind, kind, start, start,
         end, end, room_id, room_id, limit, offset),
    )
    return cursor.fetchall()


def get_owner_cleaning(cursor, task_id):
    cursor.execute(
        f"""SELECT {_CLEANING_COLUMNS} FROM public.room_cleaning c
        JOIN public.rooms r ON r.komnata_id=c.komnata_id
        JOIN public.employees e ON e.sotrudnik_id=c.sotrudnik_id WHERE c.uborka_id=%s""", (task_id,),
    )
    return cursor.fetchone()


def owner_cleaning_choices(cursor):
    cursor.execute("SELECT komnata_id,nomer_komnaty,status FROM public.rooms ORDER BY nomer_komnaty,komnata_id")
    rooms = cursor.fetchall()
    cursor.execute("""SELECT sotrudnik_id,concat_ws(' ',familiya,imya) FROM public.employees
                   WHERE dolzhnost='Housekeeper' AND status_sotrudnika='active'
                   ORDER BY familiya,imya,sotrudnik_id""")
    return rooms, cursor.fetchall()


def cleaning_task_reference(cursor, task_id):
    cursor.execute("SELECT komnata_id,sotrudnik_id FROM public.room_cleaning WHERE uborka_id=%s", (task_id,))
    return cursor.fetchone()


def lock_owner_cleaning(cursor, task_id):
    cursor.execute("""SELECT komnata_id,sotrudnik_id,status_uborki,data_uborki
                      FROM public.room_cleaning WHERE uborka_id=%s FOR UPDATE""", (task_id,))
    return cursor.fetchone()


def owner_open_cleaning_tasks(cursor, room_id):
    cursor.execute("""SELECT uborka_id FROM public.room_cleaning WHERE komnata_id=%s
                   AND status_uborki IN ('scheduled','in_progress') ORDER BY uborka_id FOR UPDATE""", (room_id,))
    return cursor.fetchall()


def owner_cleaning_today(cursor):
    cursor.execute("SELECT CURRENT_DATE")
    return cursor.fetchone()[0]


def insert_owner_cleaning(cursor, *, room_id, employee_id, scheduled_on, kind, start_time, notes, actor_id):
    audit = f"Создано Owner, аккаунт {actor_id}; сотрудник {employee_id}"
    if start_time is not None:
        audit += f", плановое начало {start_time:%H:%M}"
    cursor.execute("""INSERT INTO public.room_cleaning
        (komnata_id,sotrudnik_id,data_uborki,tip_uborki,vremya_nachala,status_uborki,primechaniya)
        VALUES (%s,%s,%s,%s,%s,'scheduled',concat_ws(E'\n',NULLIF(%s,''),%s || ' · ' || LOCALTIMESTAMP::text))
        RETURNING uborka_id""", (room_id, employee_id, scheduled_on, kind, start_time, notes, audit))
    return cursor.fetchone()[0]


def assign_owner_cleaning(cursor, task_id, employee_id, actor_id):
    note = f"Назначение изменено Owner, аккаунт {actor_id}; прежний сотрудник "
    cursor.execute("""UPDATE public.room_cleaning SET sotrudnik_id=%s,
        primechaniya=concat_ws(E'\n',primechaniya,%s || sotrudnik_id::text || ' → ' || %s::text
            || ' · ' || LOCALTIMESTAMP::text)
        WHERE uborka_id=%s AND status_uborki='scheduled'""", (employee_id, note, employee_id, task_id))
    return cursor.rowcount == 1


def transition_owner_cleaning(cursor, task_id, expected, target, actor_id):
    note = f"Статус {expected} → {target}; Owner, аккаунт {actor_id}"
    cursor.execute("""UPDATE public.room_cleaning SET status_uborki=%s,
        vremya_nachala=CASE WHEN %s='in_progress' THEN LOCALTIME ELSE vremya_nachala END,
        vremya_okonchaniya=CASE WHEN %s='completed' THEN
            CASE WHEN vremya_nachala IS NULL OR LOCALTIME>vremya_nachala THEN LOCALTIME ELSE NULL END
            ELSE vremya_okonchaniya END,
        primechaniya=concat_ws(E'\n',primechaniya,%s || ' · ' || LOCALTIMESTAMP::text)
        WHERE uborka_id=%s AND status_uborki=%s""", (target, target, target, note, task_id, expected))
    return cursor.rowcount == 1

BOOKING_SORT_COLUMNS = {
    "booking_id": "details.bron_id",
    "guest_name": "lower(concat_ws(' ', details.familiya_gostya, details.imya_gostya))",
    "room_number": "details.nomer_komnaty",
    "check_in": "details.data_zaezda",
    "check_out": "details.data_viezda",
    "total_price": "details.itogovaya_cena",
    "status": "details.status_broni",
    "created_at": "booking.data_broni",
}


def lock_owner_bootstrap(cursor: Any) -> None:
    """Serialize one-time Owner bootstrap attempts until the transaction ends."""
    cursor.execute(
        "SELECT pg_advisory_xact_lock(%s::integer, %s::integer)", (1162620239, 1)
    )


def owner_exists(cursor: Any) -> bool:
    cursor.execute(
        "SELECT EXISTS (SELECT 1 FROM elio_users WHERE user_role = %s)",
        ("owner",),
    )
    row = cursor.fetchone()
    return bool(row[0] if not isinstance(row, dict) else next(iter(row.values())))


def create_owner(cursor: Any, *, username: str, password_hash: str) -> int:
    """Insert the independent Owner account and return its generated ID."""
    cursor.execute(
        """
        INSERT INTO elio_users (employee_id, username, password_hash, user_role, is_active)
        VALUES (NULL, %s, %s, 'owner', TRUE)
        RETURNING user_id
        """,
        (username, password_hash),
    )
    row = cursor.fetchone()
    return int(row[0] if not isinstance(row, dict) else row["user_id"])


def find_user_by_username(cursor: Any, username: str) -> dict[str, Any] | None:
    cursor.execute(
        """
        SELECT user_id, username, password_hash, user_role, employee_id, is_active,
               must_change_password, session_version
        FROM elio_users
        WHERE lower(username) = lower(%s)
        LIMIT 1
        FOR UPDATE
        """,
        (username,),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    if isinstance(row, dict):
        return row
    return dict(
        zip(
            ("user_id", "username", "password_hash", "user_role", "employee_id", "is_active",
             "must_change_password", "session_version"),
            row,
            strict=True,
        )
    )


def update_last_login(cursor: Any, user_id: int) -> None:
    cursor.execute(
        "UPDATE elio_users SET last_login = CURRENT_TIMESTAMP WHERE user_id = %s",
        (user_id,),
    )


def employee_exists(cursor: Any, employee_id: int) -> bool:
    cursor.execute(
        "SELECT EXISTS (SELECT 1 FROM employees WHERE sotrudnik_id = %s)",
        (employee_id,),
    )
    row = cursor.fetchone()
    return bool(row[0] if not isinstance(row, dict) else next(iter(row.values())))


ROOM_SORT_COLUMNS = {
    "number": "nomer_komnaty",
    "category": "kategoriya",
    "price": "cena_za_noch",
    "status": "status",
}


def list_rooms(
    cursor: Any, *, search: str, category_matches: tuple[str, ...], status: str | None,
    sort_by: str, descending: bool, offset: int, limit: int,
) -> list[tuple]:
    column = ROOM_SORT_COLUMNS[sort_by]
    direction = "DESC" if descending else "ASC"
    pattern = "%" + search.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
    cursor.execute(
        f"""
        SELECT komnata_id, nomer_komnaty, kategoriya, etazh, vmestimost, cena_za_noch, status
        FROM rooms
        WHERE (%s::text IS NULL OR status = %s)
          AND (%s = '' OR nomer_komnaty ILIKE %s ESCAPE '!'
                       OR kategoriya ILIKE %s ESCAPE '!'
                       OR kategoriya = ANY(%s::text[]))
        ORDER BY {column} {direction}, komnata_id ASC
        LIMIT %s OFFSET %s
        """,
        (status, status, search, pattern, pattern, list(category_matches), limit, offset),
    )
    return cursor.fetchall()


def get_room_details(cursor: Any, room_id: int) -> tuple | None:
    cursor.execute(
        """
        SELECT komnata_id, nomer_komnaty, kategoriya, etazh, vmestimost, cena_za_noch, status,
               data_poslednei_uborki, opisanie
        FROM rooms WHERE komnata_id = %s
        """,
        (room_id,),
    )
    return cursor.fetchone()


def list_room_bookings(cursor: Any, room_id: int, *, limit: int) -> list[tuple]:
    cursor.execute(
        """
        SELECT bron_id, data_zaezda, data_viezda, status_broni
        FROM bookings WHERE komnata_id = %s
        ORDER BY data_zaezda DESC, bron_id DESC
        LIMIT %s
        """,
        (room_id, limit),
    )
    return cursor.fetchall()


def list_guests(cursor: Any, *, search: str, after_id: int | None, limit: int) -> list[tuple]:
    # Treat SQL wildcard characters as literal characters in a directory search.
    pattern = "%" + search.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
    cursor.execute(
        """
        SELECT gost_id, imya, familiya, telefon, pochta, data_registracii
        FROM guests
        WHERE (%s::integer IS NULL OR gost_id > %s) AND (
            %s = '' OR imya ILIKE %s ESCAPE '!' OR familiya ILIKE %s ESCAPE '!'
            OR concat_ws(' ', imya, familiya) ILIKE %s ESCAPE '!'
            OR concat_ws(' ', familiya, imya) ILIKE %s ESCAPE '!'
            OR telefon ILIKE %s ESCAPE '!' OR pochta ILIKE %s ESCAPE '!'
        )
        ORDER BY gost_id
        LIMIT %s
        """,
        (after_id, after_id, search, *([pattern] * 6), limit),
    )
    return cursor.fetchall()


def get_guest_details(cursor: Any, guest_id: int) -> tuple | None:
    cursor.execute(
        """
        SELECT gost_id, imya, familiya, telefon, pochta, data_registracii,
               data_rozhdeniya, grazhdanstvo, gorod
        FROM guests WHERE gost_id = %s
        """,
        (guest_id,),
    )
    return cursor.fetchone()


def list_guest_bookings(cursor: Any, guest_id: int, *, limit: int) -> list[tuple]:
    cursor.execute(
        """
        SELECT b.bron_id, r.nomer_komnaty, b.data_zaezda, b.data_viezda, b.status_broni
        FROM bookings AS b JOIN rooms AS r ON r.komnata_id = b.komnata_id
        WHERE b.gost_id = %s
        ORDER BY b.data_zaezda DESC, b.bron_id DESC
        LIMIT %s
        """,
        (guest_id, limit),
    )
    return cursor.fetchall()


def insert_guest(
    cursor: Any, *, first_name: str, last_name: str, birth_date: date,
    phone: str, email: str, document_number: str, citizenship: str, city: str,
) -> int:
    cursor.execute(
        """
        INSERT INTO guests (imya, familiya, data_rozhdeniya, telefon, pochta,
                            nomer_dokumenta, grazhdanstvo, gorod)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING gost_id
        """,
        (first_name, last_name, birth_date, phone, email, document_number, citizenship, city),
    )
    return cursor.fetchone()[0]


def reservation_guest_checks(
    cursor: Any, *, birth_date: date, phone: str, email: str, document_number: str
) -> tuple[bool, bool, bool, bool]:
    cursor.execute(
        """
        SELECT %s <= (CURRENT_DATE - INTERVAL '18 years')::date,
               EXISTS (SELECT FROM guests WHERE telefon = %s),
               EXISTS (SELECT FROM guests WHERE pochta = %s),
               EXISTS (SELECT FROM guests WHERE nomer_dokumenta = %s)
        """,
        (birth_date, phone, email, document_number),
    )
    return cursor.fetchone()


def reservation_stay_date(cursor: Any) -> date:
    cursor.execute("SELECT CURRENT_DATE")
    return cursor.fetchone()[0]


_RESERVATION_ROOM_COLUMNS = """
    r.komnata_id, r.nomer_komnaty, r.kategoriya, r.etazh, r.vmestimost, r.cena_za_noch, r.status
"""
_RESERVATION_OVERLAP = """
    SELECT 1 FROM bookings AS b
    WHERE b.komnata_id = r.komnata_id AND b.status_broni IN ('reserved', 'checked_in')
      AND b.data_zaezda < %s AND b.data_viezda > %s
"""


def list_reservation_rooms(
    cursor: Any, *, category: str, party_size: int, statuses: tuple[str, ...],
    check_in: date, check_out: date,
) -> list[tuple]:
    cursor.execute(
        f"""
        SELECT {_RESERVATION_ROOM_COLUMNS} FROM rooms AS r
        WHERE r.kategoriya = %s AND r.vmestimost >= %s AND r.status = ANY(%s)
          AND NOT EXISTS ({_RESERVATION_OVERLAP})
        ORDER BY r.cena_za_noch, r.nomer_komnaty, r.komnata_id
        """,
        (category, party_size, list(statuses), check_out, check_in),
    )
    return cursor.fetchall()


def reservation_calendar_inventory(
    cursor: Any, *, category: str, statuses: tuple[str, ...], start: date, end: date,
) -> list[tuple]:
    """Return candidate rooms and active stays touching the calendar window."""
    cursor.execute(
        """
        SELECT r.komnata_id, r.vmestimost, r.status, b.data_zaezda, b.data_viezda
        FROM rooms AS r
        LEFT JOIN bookings AS b ON b.komnata_id = r.komnata_id
          AND b.status_broni IN ('reserved', 'checked_in')
          AND b.data_zaezda < %s AND b.data_viezda > %s
        WHERE r.kategoriya = %s AND r.status = ANY(%s)
        """,
        (end, start, category, list(statuses)),
    )
    return cursor.fetchall()


def get_reservation_room(cursor: Any, room_id: int, *, lock: bool = False) -> tuple | None:
    cursor.execute(
        f"SELECT {_RESERVATION_ROOM_COLUMNS} FROM rooms AS r WHERE r.komnata_id = %s"
        + (" FOR UPDATE" if lock else ""),
        (room_id,),
    )
    return cursor.fetchone()


def reservation_room_has_overlap(
    cursor: Any, *, room_id: int, check_in: date, check_out: date
) -> bool:
    cursor.execute(
        f"SELECT EXISTS ({_RESERVATION_OVERLAP}) FROM rooms AS r WHERE r.komnata_id = %s",
        (check_out, check_in, room_id),
    )
    return cursor.fetchone()[0]


def lock_reservation_schema(cursor: Any) -> bool:
    """Require the migrated relations and keep the rollback from removing them mid-write."""
    cursor.execute(
        "LOCK TABLE public.booking_occupants, public.booking_preferences, public.bookings"
        " IN ACCESS SHARE MODE"
    )
    cursor.execute(
        """
        SELECT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'public.bookings'::regclass
              AND conname = 'bookings_no_active_room_overlap'
              AND contype = 'x' AND convalidated
        )
        """
    )
    return cursor.fetchone()[0]


def get_booking_room_id(cursor: Any, booking_id: int) -> int | None:
    cursor.execute("SELECT komnata_id FROM public.bookings WHERE bron_id = %s", (booking_id,))
    row = cursor.fetchone()
    return None if row is None else row[0]


def lock_booking_for_transition(cursor: Any, booking_id: int) -> tuple | None:
    cursor.execute(
        """
        SELECT komnata_id, status_broni, data_zaezda, CURRENT_DATE
        FROM public.bookings WHERE bron_id = %s FOR UPDATE
        """,
        (booking_id,),
    )
    return cursor.fetchone()


def room_has_other_checked_in_booking(cursor: Any, room_id: int, booking_id: int) -> bool:
    cursor.execute(
        """
        SELECT EXISTS (
            SELECT 1 FROM public.bookings
            WHERE komnata_id = %s AND bron_id <> %s AND status_broni = 'checked_in'
        )
        """,
        (room_id, booking_id),
    )
    return cursor.fetchone()[0]


def update_booking_transition(
    cursor: Any, booking_id: int, expected_status: str, new_status: str,
) -> bool:
    cursor.execute(
        """
        UPDATE public.bookings SET status_broni = %s
        WHERE bron_id = %s AND status_broni = %s
        """,
        (new_status, booking_id, expected_status),
    )
    return cursor.rowcount == 1


def update_room_transition(
    cursor: Any, room_id: int, expected_status: str, new_status: str,
) -> bool:
    cursor.execute(
        """
        UPDATE public.rooms SET status = %s
        WHERE komnata_id = %s AND status = %s
        """,
        (new_status, room_id, expected_status),
    )
    return cursor.rowcount == 1


def insert_reservation(
    cursor: Any, *, guest_id: int, room_id: int, check_in: date, check_out: date,
    adults: int, children: int, total: Decimal, special_requests: str | None,
) -> int:
    cursor.execute(
        """
        INSERT INTO bookings (gost_id, komnata_id, data_zaezda, data_viezda,
                              vzroslye, deti, itogovaya_cena, status_broni, osobye_pozhelaniya)
        VALUES (%s, %s, %s, %s, %s, %s, %s, 'reserved', %s)
        RETURNING bron_id
        """,
        (guest_id, room_id, check_in, check_out, adults, children, total, special_requests),
    )
    return cursor.fetchone()[0]


def insert_reservation_occupant(cursor: Any, booking_id: int, *, position: int, kind: str,
                                first_name: str, last_name: str, birth_date: date | None,
                                age_at_arrival: int | None) -> None:
    cursor.execute(
        """
        INSERT INTO booking_occupants (bron_id, occupant_number, occupant_kind,
                                       first_name, last_name, birth_date, age_at_arrival)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (booking_id, position, kind, first_name, last_name, birth_date, age_at_arrival),
    )


def insert_reservation_preferences(
    cursor: Any, booking_id: int, *, bed_preference: str | None, sleeping_arrangement: str | None,
    child_separate_sleeping_place: bool | None, requested_services: str | None,
) -> None:
    cursor.execute(
        """
        INSERT INTO booking_preferences (bron_id, bed_preference, sleeping_arrangement,
                                         child_separate_sleeping_place, requested_services)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (booking_id, bed_preference, sleeping_arrangement, child_separate_sleeping_place,
         requested_services),
    )


def get_account_access_state(
    cursor: Any, user_id: int, *, lock_account: bool = False
) -> dict[str, Any] | None:
    """Read account and employment state together without credential fields."""
    query = """
        SELECT u.user_role, u.employee_id, u.is_active, e.dolzhnost, e.status_sotrudnika,
               u.must_change_password, u.session_version
        FROM elio_users AS u
        LEFT JOIN employees AS e ON e.sotrudnik_id = u.employee_id
        WHERE u.user_id = %s
        """
    cursor.execute(
        query + ("FOR SHARE OF u" if lock_account else ""),
        (user_id,),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    if isinstance(row, dict):
        return row
    keys = ("user_role", "employee_id", "is_active", "dolzhnost", "status_sotrudnika",
            "must_change_password", "session_version")
    return dict(zip(keys, row, strict=True))


def lock_employee_for_account(
    cursor: Any, employee_id: int, *, shared: bool = False
) -> dict[str, str] | None:
    """Lock an employee row during eligibility validation and account insertion."""
    cursor.execute(
        """
        SELECT dolzhnost, status_sotrudnika
        FROM employees
        WHERE sotrudnik_id = %s
        """ + ("FOR SHARE" if shared else "FOR UPDATE"),
        (employee_id,),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    if isinstance(row, dict):
        return row
    return {"dolzhnost": row[0], "status_sotrudnika": row[1]}


def employee_account_exists(cursor: Any, employee_id: int) -> bool:
    cursor.execute(
        "SELECT EXISTS (SELECT 1 FROM elio_users WHERE employee_id = %s)",
        (employee_id,),
    )
    row = cursor.fetchone()
    return bool(row[0] if not isinstance(row, dict) else next(iter(row.values())))


def username_exists(cursor: Any, username: str) -> bool:
    """Check usernames case-insensitively, matching the database unique index."""
    cursor.execute(
        "SELECT EXISTS (SELECT 1 FROM elio_users WHERE lower(username) = lower(%s))",
        (username,),
    )
    row = cursor.fetchone()
    return bool(row[0] if not isinstance(row, dict) else next(iter(row.values())))


def create_user(
    cursor: Any,
    *,
    username: str,
    password_hash: str,
    user_role: str,
    employee_id: int | None,
) -> int:
    cursor.execute(
        """
        INSERT INTO elio_users (employee_id, username, password_hash, user_role, must_change_password)
        VALUES (%s, %s, %s, %s, TRUE)
        RETURNING user_id
        """,
        (employee_id, username, password_hash, user_role),
    )
    row = cursor.fetchone()
    return int(row[0] if not isinstance(row, dict) else row["user_id"])


def list_employee_accounts(cursor: Any) -> list[tuple]:
    cursor.execute("""
        SELECT e.sotrudnik_id, e.imya, e.familiya, e.dolzhnost, e.status_sotrudnika,
               u.username, u.user_role, u.is_active, u.must_change_password,
               u.created_at, u.last_login
        FROM employees AS e LEFT JOIN elio_users AS u ON u.employee_id = e.sotrudnik_id
        ORDER BY e.familiya, e.imya, e.sotrudnik_id
        """)
    return cursor.fetchall()


def set_employee_account_active(cursor: Any, employee_id: int, active: bool) -> bool:
    cursor.execute("""
        UPDATE elio_users SET is_active = %s, session_version = session_version + 1
        WHERE employee_id = %s AND user_role = 'employee' AND is_active <> %s
        """, (active, employee_id, active))
    return cursor.rowcount == 1


def reset_employee_password(cursor: Any, employee_id: int, password_hash: str) -> bool:
    cursor.execute("""
        UPDATE elio_users
        SET password_hash = %s, must_change_password = TRUE, session_version = session_version + 1
        WHERE employee_id = %s AND user_role = 'employee'
        """, (password_hash, employee_id))
    return cursor.rowcount == 1


def lock_pending_password(cursor: Any, user_id: int, employee_id: int, version: int) -> str | None:
    cursor.execute("""
        SELECT password_hash FROM elio_users
        WHERE user_id = %s AND employee_id = %s AND session_version = %s
          AND user_role = 'employee' AND is_active AND must_change_password
        FOR UPDATE
        """, (user_id, employee_id, version))
    row = cursor.fetchone()
    return row[0] if row is not None else None


def complete_password_change(cursor: Any, user_id: int, password_hash: str) -> int:
    cursor.execute("""
        UPDATE elio_users
        SET password_hash = %s, must_change_password = FALSE, session_version = session_version + 1
        WHERE user_id = %s RETURNING session_version
        """, (password_hash, user_id))
    return cursor.fetchone()[0]


def get_owner_dashboard_metrics(cursor: Any) -> dict[str, Any]:
    """Read dashboard counts and current-month paid revenue."""
    cursor.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM rooms) AS total_rooms,
            (SELECT COUNT(*) FROM rooms WHERE status = %s) AS available_rooms,
            (SELECT COUNT(*) FROM rooms WHERE status = %s) AS occupied_rooms,
            (SELECT COUNT(*) FROM rooms WHERE status = %s) AS reserved_rooms,
            (SELECT COUNT(*) FROM bookings WHERE status_broni IN (%s, %s)) AS active_bookings,
            (SELECT COUNT(*) FROM guests) AS total_guests,
            (SELECT COUNT(*) FROM payments) AS total_payments,
            COALESCE((
                SELECT SUM(summa)
                FROM payments
                WHERE status_platezha = %s
                  AND data_platezha >= date_trunc('month', CURRENT_DATE::timestamp)
                  AND data_platezha < date_trunc('month', CURRENT_DATE::timestamp)
                                      + INTERVAL '1 month'
            ), 0) AS revenue_this_month
        """,
        ("available", "occupied", "reserved", "reserved", "checked_in", "paid"),
    )
    row = cursor.fetchone()
    keys = (
        "total_rooms",
        "available_rooms",
        "occupied_rooms",
        "reserved_rooms",
        "active_bookings",
        "total_guests",
        "total_payments",
        "revenue_this_month",
    )
    if isinstance(row, dict):
        return row
    return dict(zip(keys, row, strict=True))


def get_recent_bookings(cursor: Any, limit: int = 8) -> list[dict[str, Any]]:
    """Read recent bookings from the existing details view."""
    cursor.execute(
        """
        SELECT
            details.bron_id,
            details.imya_gostya,
            details.familiya_gostya,
            details.nomer_komnaty,
            details.data_zaezda,
            details.data_viezda,
            details.status_broni
        FROM booking_details_view AS details
        JOIN bookings AS booking ON booking.bron_id = details.bron_id
        ORDER BY booking.data_broni DESC, details.bron_id DESC
        LIMIT %s
        """,
        (limit,),
    )
    keys = (
        "bron_id",
        "imya_gostya",
        "familiya_gostya",
        "nomer_komnaty",
        "data_zaezda",
        "data_viezda",
        "status_broni",
    )
    rows = cursor.fetchall()
    return [row if isinstance(row, dict) else dict(zip(keys, row, strict=True)) for row in rows]


def list_booking_rows(
    cursor: Any,
    *,
    search: str = "",
    status: str | None = None,
    sort_by: str = "created_at",
    sort_direction: str = "desc",
) -> list[dict[str, Any]]:
    """List bookings with parameterized filters and allowlisted sorting."""
    sort_expression = BOOKING_SORT_COLUMNS.get(sort_by)
    if sort_expression is None:
        raise ValueError("Unsupported booking sort field")
    if sort_direction not in ("asc", "desc"):
        raise ValueError("Unsupported booking sort direction")

    conditions: list[str] = []
    params: list[Any] = []
    if search:
        pattern = f"%{search}%"
        conditions.append(
            """(
                concat_ws(' ', details.imya_gostya, details.familiya_gostya) ILIKE %s
                OR details.imya_gostya ILIKE %s
                OR details.familiya_gostya ILIKE %s
                OR details.nomer_komnaty ILIKE %s
                OR details.bron_id::text ILIKE %s
            )"""
        )
        params.extend((pattern, pattern, pattern, pattern, pattern))
    if status is not None:
        conditions.append("details.status_broni = %s")
        params.append(status)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    direction = sort_direction.upper()
    cursor.execute(
        f"""
        SELECT
            details.bron_id,
            details.imya_gostya,
            details.familiya_gostya,
            details.nomer_komnaty,
            details.data_zaezda,
            details.data_viezda,
            details.itogovaya_cena,
            details.status_broni,
            booking.data_broni
        FROM booking_details_view AS details
        JOIN bookings AS booking ON booking.bron_id = details.bron_id
        {where_clause}
        ORDER BY {sort_expression} {direction} NULLS LAST, details.bron_id DESC
        """,
        tuple(params),
    )
    keys = (
        "bron_id",
        "imya_gostya",
        "familiya_gostya",
        "nomer_komnaty",
        "data_zaezda",
        "data_viezda",
        "itogovaya_cena",
        "status_broni",
        "data_broni",
    )
    rows = cursor.fetchall()
    return [row if isinstance(row, dict) else dict(zip(keys, row, strict=True)) for row in rows]


def get_booking_details(cursor: Any, booking_id: int) -> dict[str, Any] | None:
    """Read one booking with related guest and room information."""
    cursor.execute(
        """
        SELECT
            b.bron_id,
            b.data_broni,
            g.imya AS imya_gostya,
            g.familiya AS familiya_gostya,
            g.telefon AS telefon_gostya,
            g.pochta AS pochta_gostya,
            r.nomer_komnaty,
            r.kategoriya,
            r.etazh,
            r.vmestimost,
            r.cena_za_noch,
            b.data_zaezda,
            b.data_viezda,
            b.vzroslye,
            b.deti,
            b.itogovaya_cena,
            b.status_broni,
            b.osobye_pozhelaniya
        FROM bookings AS b
        JOIN guests AS g ON g.gost_id = b.gost_id
        JOIN rooms AS r ON r.komnata_id = b.komnata_id
        WHERE b.bron_id = %s
        """,
        (booking_id,),
    )
    row = cursor.fetchone()
    if row is None or isinstance(row, dict):
        return row
    keys = (
        "bron_id",
        "data_broni",
        "imya_gostya",
        "familiya_gostya",
        "telefon_gostya",
        "pochta_gostya",
        "nomer_komnaty",
        "kategoriya",
        "etazh",
        "vmestimost",
        "cena_za_noch",
        "data_zaezda",
        "data_viezda",
        "vzroslye",
        "deti",
        "itogovaya_cena",
        "status_broni",
        "osobye_pozhelaniya",
    )
    return dict(zip(keys, row, strict=True))


def list_booking_payments(cursor: Any, booking_id: int) -> list[dict[str, Any]]:
    """Read payment history linked to a booking."""
    cursor.execute(
        """
        SELECT platezh_id, data_platezha, summa, sposob_oplaty,
               status_platezha, nomer_tranzakcii
        FROM payments
        WHERE bron_id = %s
        ORDER BY data_platezha DESC, platezh_id DESC
        """,
        (booking_id,),
    )
    keys = (
        "platezh_id",
        "data_platezha",
        "summa",
        "sposob_oplaty",
        "status_platezha",
        "nomer_tranzakcii",
    )
    rows = cursor.fetchall()
    return [row if isinstance(row, dict) else dict(zip(keys, row, strict=True)) for row in rows]


def get_payment_booking_total(cursor: Any, booking_id: int, *, lock: bool = False) -> Decimal | None:
    cursor.execute(
        "SELECT itogovaya_cena FROM public.bookings WHERE bron_id = %s"
        + (" FOR UPDATE" if lock else ""),
        (booking_id,),
    )
    row = cursor.fetchone()
    return None if row is None else row[0]


def get_booking_payment_totals(cursor: Any, booking_id: int) -> tuple:
    cursor.execute(
        """
        SELECT COALESCE(SUM(summa) FILTER (WHERE status_platezha = 'paid'), 0),
               COALESCE(BOOL_OR(status_platezha = 'refunded'), FALSE)
        FROM public.payments WHERE bron_id = %s
        """,
        (booking_id,),
    )
    return cursor.fetchone()


def insert_booking_payment(cursor: Any, *, booking_id: int, amount: Decimal, method: str) -> int:
    cursor.execute(
        """
        INSERT INTO public.payments (bron_id, summa, sposob_oplaty, status_platezha)
        VALUES (%s, %s, %s, 'paid')
        RETURNING platezh_id
        """,
        (booking_id, amount, method),
    )
    return cursor.fetchone()[0]


def room_has_current_reservation(cursor: Any, room_id: int) -> bool:
    cursor.execute(
        """
        SELECT EXISTS (
            SELECT 1 FROM public.bookings WHERE komnata_id = %s
            AND (status_broni = 'checked_in' OR
                (status_broni = 'reserved' AND data_zaezda < CURRENT_DATE + 1
                 AND data_viezda > CURRENT_DATE))
        )
        """,
        (room_id,),
    )
    return cursor.fetchone()[0]


def lock_open_cleaning_jobs(cursor: Any, room_id: int) -> list[tuple]:
    cursor.execute(
        """
        SELECT uborka_id FROM public.room_cleaning
        WHERE komnata_id = %s AND data_uborki <= CURRENT_DATE
          AND status_uborki IN ('scheduled', 'in_progress')
        ORDER BY data_uborki DESC, uborka_id DESC LIMIT 2 FOR UPDATE
        """,
        (room_id,),
    )
    return cursor.fetchall()


def record_cleaning_completion(cursor: Any, room_id: int, employee_id: int, job_id: int | None) -> None:
    # Notes retain the completion date even for an older scheduled job.
    note = "Завершение подтверждено Reception, сотрудник " + str(employee_id)
    if job_id is None:
        cursor.execute(
            """
            INSERT INTO public.room_cleaning
                (komnata_id, sotrudnik_id, data_uborki, vremya_okonchaniya,
                 tip_uborki, status_uborki, primechaniya)
            VALUES (%s, %s, CURRENT_DATE, LOCALTIME, 'checkout', 'completed',
                    %s || ' · ' || LOCALTIMESTAMP::text)
            """,
            (room_id, employee_id, note),
        )
    else:
        cursor.execute(
            """
            UPDATE public.room_cleaning SET status_uborki = 'completed',
                vremya_okonchaniya = CASE
                    WHEN vremya_nachala IS NULL OR LOCALTIME > vremya_nachala THEN LOCALTIME
                    ELSE NULL END,
                primechaniya = concat_ws(E'\n', primechaniya, %s || ' · ' || LOCALTIMESTAMP::text)
            WHERE uborka_id = %s
            """,
            (note, job_id),
        )


def make_cleaned_room_available(cursor: Any, room_id: int) -> bool:
    cursor.execute(
        """
        UPDATE public.rooms SET status = 'available', data_poslednei_uborki = CURRENT_DATE
        WHERE komnata_id = %s AND status = 'cleaning'
        """,
        (room_id,),
    )
    return cursor.rowcount == 1


def get_reception_overview(cursor: Any) -> tuple:
    cursor.execute(
        """
        SELECT CURRENT_DATE, b.arrivals, b.departures, r.occupied, r.available, b.upcoming
        FROM (
            SELECT COUNT(*) FILTER (WHERE data_zaezda = CURRENT_DATE AND status_broni = 'reserved') AS arrivals,
                   COUNT(*) FILTER (WHERE data_viezda = CURRENT_DATE AND status_broni = 'checked_in') AS departures,
                   COUNT(*) FILTER (WHERE data_zaezda > CURRENT_DATE AND status_broni = 'reserved') AS upcoming
            FROM public.bookings
        ) AS b CROSS JOIN (
            SELECT COUNT(*) FILTER (WHERE status = 'occupied') AS occupied,
                   COUNT(*) FILTER (WHERE status = 'available') AS available
            FROM public.rooms
        ) AS r
        """
    )
    return cursor.fetchone()


def list_reception_upcoming(cursor: Any, *, limit: int = 5) -> list[tuple]:
    cursor.execute(
        """
        SELECT b.bron_id, g.imya, g.familiya, r.nomer_komnaty, b.data_zaezda, b.data_viezda
        FROM public.bookings b JOIN public.guests g ON g.gost_id = b.gost_id
        JOIN public.rooms r ON r.komnata_id = b.komnata_id
        WHERE b.status_broni = 'reserved' AND b.data_zaezda > CURRENT_DATE
        ORDER BY b.data_zaezda, b.bron_id LIMIT %s
        """,
        (limit,),
    )
    return cursor.fetchall()


def list_payment_rows(cursor: Any, *, status: str | None, limit: int, offset: int) -> list[tuple]:
    cursor.execute(
        """
        SELECT p.platezh_id, p.bron_id, g.imya, g.familiya, p.summa, p.sposob_oplaty,
               p.status_platezha, p.data_platezha
        FROM public.payments p JOIN public.bookings b ON b.bron_id = p.bron_id
        JOIN public.guests g ON g.gost_id = b.gost_id
        WHERE (%s::text IS NULL OR p.status_platezha = %s)
        ORDER BY p.data_platezha DESC, p.platezh_id DESC LIMIT %s OFFSET %s
        """,
        (status, status, limit, offset),
    )
    return cursor.fetchall()


def get_owner_report_payments(cursor: Any, start: date, end: date) -> tuple:
    cursor.execute(
        """
        SELECT COALESCE(SUM(summa), 0), COUNT(*)
        FROM public.payments WHERE status_platezha = 'paid'
          AND data_platezha >= %s::date AND data_platezha < %s::date + 1
        """, (start, end),
    )
    return cursor.fetchone()


def get_owner_report_methods(cursor: Any, start: date, end: date) -> list[tuple]:
    cursor.execute(
        """
        SELECT sposob_oplaty, COUNT(*), SUM(summa)
        FROM public.payments WHERE status_platezha = 'paid'
          AND data_platezha >= %s::date AND data_platezha < %s::date + 1
        GROUP BY sposob_oplaty ORDER BY sposob_oplaty
        """, (start, end),
    )
    return cursor.fetchall()


def get_owner_report_bookings(cursor: Any, start: date, end: date) -> tuple:
    cursor.execute(
        """
        SELECT COUNT(*) FILTER (WHERE data_broni BETWEEN %s AND %s),
               COUNT(*) FILTER (WHERE data_zaezda BETWEEN %s AND %s AND status_broni <> 'cancelled'),
               COUNT(*) FILTER (WHERE data_viezda BETWEEN %s AND %s AND status_broni <> 'cancelled')
        FROM public.bookings
        """, (start, end, start, end, start, end),
    )
    return cursor.fetchone()


def get_owner_report_statuses(cursor: Any, start: date, end: date) -> list[tuple]:
    cursor.execute(
        """
        SELECT status_broni, COUNT(*) FROM public.bookings
        WHERE data_broni BETWEEN %s AND %s GROUP BY status_broni ORDER BY status_broni
        """, (start, end),
    )
    return cursor.fetchall()


def get_owner_report_room_nights(cursor: Any, start: date, end: date) -> tuple:
    cursor.execute(
        """
        WITH merged AS (
            SELECT komnata_id,
                   range_agg(daterange(GREATEST(data_zaezda, %s::date),
                                       LEAST(data_viezda, %s::date + 1), '[)')) AS stays
            FROM public.bookings
            WHERE status_broni IN ('reserved', 'checked_in', 'checked_out')
              AND data_zaezda < %s::date + 1 AND data_viezda > %s::date
            GROUP BY komnata_id
        )
        SELECT COALESCE((SELECT SUM(upper(stay) - lower(stay))
                        FROM merged CROSS JOIN LATERAL unnest(stays) AS periods(stay)), 0),
               (SELECT COUNT(*) FROM public.rooms) * (%s::date - %s::date + 1)
        """, (start, end, end, start, end, start),
    )
    return cursor.fetchone()
