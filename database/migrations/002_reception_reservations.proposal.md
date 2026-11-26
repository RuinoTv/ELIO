# Reception reservations — migration proposal for approval

Status: historical design proposal. This is not a current installation instruction. The verified test schema and database/setup already include migration 002. Do not apply it again to a fresh installation prepared by scripts.setup_demo. The observations below describe the earlier inspection state, not the current database.

## Verified schema

- `bookings` has an identity key `bron_id`, one lead guest FK `gost_id`, one room FK `komnata_id`, booking/arrival/departure dates, adult and child counts, a positive `numeric(12,2)` total, a checked booking status, and optional `osobye_pozhelaniya` text. Departure must follow arrival and booking date cannot follow arrival. Its only index is the primary key. It has no overlap constraint or user-defined trigger.
- `guests` has identity key `gost_id`, required names, birth date, phone, email, document, citizenship and city. Its checks require adulthood at registration and a specific phone format. Phone, email and document are separately unique. It is unsuitable as a mandatory record for every child or companion.
- `rooms` has identity key `komnata_id`, unique room number, floor, category, occupancy capacity (1–5 allowed), positive nightly rate, operational status, required access level, optional last cleaning date and description. The category values are `Economy`, `Business`, and `Luxury`. The configured status values are `available`, `reserved`, `occupied`, `cleaning`, and `maintenance`. There is no bed configuration, room size or dated maintenance inventory.
- `payments` references `bookings.bron_id`. It records an amount, payment time, method, status, optional transaction number and notes. There is no service catalogue or service pricing. `room_cleaning` links rooms and employees to dated cleaning work. `work_shifts` links dated shifts to employees. Neither provides a reservation availability calendar.
- `elio_users.employee_id` references `employees.sotrudnik_id`. The deployed account fields include `must_change_password` and `session_version`. The existing booking details view joins the lead guest and room. The employee details view includes salary information and is outside this workflow.
- Confirmed booking states are `reserved`, `checked_in`, `checked_out`, and `cancelled`. A read-only aggregate check found zero overlapping pairs of `reserved` / `checked_in` bookings at inspection time. The `btree_gist` extension is available on the server and was not installed in RRRT.

## Proposed data model

Keep the lead guest and party counts on `bookings`. Add one row per additional adult or child to `booking_occupants`, keyed by booking ID and position in the party. A companion adult has a birth date. A child has a declared age on arrival, from 0 to 17. Both have names. Age for adults and the equality between companion rows and declared party counts are checked by the reservation service before insert. The lead guest counts as one adult. Companion documents and contact details are outside the proposed model and would require a specific hotel requirement.

Add an optional one-to-one `booking_preferences` row for bed preference, sleeping arrangement notes, a separate sleeping place request for children, and requested services. Every field describes a request. Keep general special requests in the existing `osobye_pozhelaniya` field. Room descriptions remain descriptive text and do not confirm a bed configuration. Requested services carry no fees or payment promises.

Existing bookings retain their lead guest, counts, dates, total and status. Their additional occupants and preferences remain unknown. No synthetic data or backfill is needed. Both new tables restrict deletion of a referenced booking. Their primary keys support booking-scoped lookups. The exclusion constraint creates a GiST index for active room and date-range conflicts.

## Forward SQL for review

```sql
BEGIN;

CREATE EXTENSION btree_gist;

ALTER TABLE public.bookings
    ADD CONSTRAINT bookings_no_active_room_overlap
    EXCLUDE USING gist (
        komnata_id WITH =,
        daterange(data_zaezda, data_viezda, '[)') WITH &&
    ) WHERE (status_broni IN ('reserved', 'checked_in'));

CREATE TABLE public.booking_occupants (
    bron_id integer NOT NULL REFERENCES public.bookings(bron_id) ON DELETE RESTRICT,
    occupant_number smallint NOT NULL CHECK (occupant_number > 0),
    occupant_kind text NOT NULL CHECK (occupant_kind IN ('adult', 'child')),
    first_name varchar(60) NOT NULL CHECK (btrim(first_name) <> ''),
    last_name varchar(60) NOT NULL CHECK (btrim(last_name) <> ''),
    birth_date date,
    age_at_arrival smallint,
    PRIMARY KEY (bron_id, occupant_number),
    CHECK (
        (occupant_kind = 'adult' AND birth_date IS NOT NULL AND age_at_arrival IS NULL)
        OR
        (occupant_kind = 'child' AND birth_date IS NULL
         AND age_at_arrival IS NOT NULL AND age_at_arrival BETWEEN 0 AND 17)
    )
);

CREATE TABLE public.booking_preferences (
    bron_id integer PRIMARY KEY REFERENCES public.bookings(bron_id) ON DELETE RESTRICT,
    bed_preference text CHECK (bed_preference IN ('single', 'double', 'twin')),
    sleeping_arrangement varchar(1000),
    child_separate_sleeping_place boolean,
    requested_services varchar(1000)
);

COMMIT;
```

Before execution, recheck conflicts and extension state. The constraint validates existing data and aborts if a conflict appeared. Stop on failure and review the data or database privileges. Do not silently repair reservations. Schedule the migration for a period when booking writes can pause, since adding the exclusion constraint locks the table.

## Rollback SQL for review

Stop reservation writers and restore the matching application version. The guard below refuses rollback while either new table contains data. After launch, any rollback requiring deletion of those rows needs a separate reviewed preservation and recovery plan. The extension can remain installed if other objects use it. Removing the constraint removes database enforcement of overlapping stays.

```sql
BEGIN;
LOCK TABLE public.booking_occupants, public.booking_preferences IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.booking_occupants)
       OR EXISTS (SELECT 1 FROM public.booking_preferences) THEN
        RAISE EXCEPTION 'Rollback blocked: preserve reservation occupants and preferences first';
    END IF;
END
$$;
ALTER TABLE public.bookings DROP CONSTRAINT bookings_no_active_room_overlap;
DROP TABLE public.booking_preferences, public.booking_occupants;
COMMIT;
-- Optional, only if installed by this migration and no other objects depend on it:
-- DROP EXTENSION btree_gist RESTRICT;
```

## Application plan after approval

1. Add a Reception-only entry in the existing Bookings page. Use a localized PySide6 wizard with a retained draft and steps for availability, room selection, lead guest, companions, requests, and review with explicit confirmation. Invalidate stale quotes or selections when dates, category or occupancy change. Retain occupant entries for correction and never truncate the party automatically.
2. Search rooms in PostgreSQL using stored category, capacity, and rate. Use half-open stays: existing arrival < requested checkout and existing checkout > requested arrival. Under the proposed same-day turnover rule, touching dates are allowed. Only `reserved` and `checked_in` are blocking reservation states. Exclude maintenance rooms while marked as such and treat cleaning and operational exceptions separately from booked date ranges. For arrival today, hold rooms still marked cleaning or occupied unless the front desk confirms readiness through the existing operational process. Review the treatment of overdue checked-in stays before opening the workflow. Use actual room data for any recommendation and show estimated nightly rate × nights.
3. Reuse guest search and registration validation. Existing guests are linked by ID. A new guest is held in the draft and inserted through the query layer during confirmation. If an existing unique phone, email or document conflicts, roll back and ask the user to find the existing guest. Do not auto-link on a partial match.
4. In one write transaction, revalidate the genuine issued session, current account, active Receptionist employment, password-change flag and session version. Require the existing booking creation permission, and the applicable room and guest permissions. Lock the room, recheck availability, capacity and the current rate, and require renewed review if the quote changes. Insert or reuse the lead guest, insert the `reserved` booking, then write occupants and requests. The exclusion constraint arbitrates overlapping concurrent writes even beyond the application room-locking protocol. Translate conflicts to an availability error and preserve the draft. Keep room operational status and payment rows outside this transaction's mutations.
5. Keep existing Guests, Rooms, Owner and read-only Booking views compatible. Add mocked validation and UI navigation tests. Use a disposable PostgreSQL database to verify constraint races, transaction rollback, phone/email/document uniqueness, adjacent stays, cancellation behavior and migration compatibility. Manually test the wizard with a test Receptionist and synthetic guest data in that environment.
