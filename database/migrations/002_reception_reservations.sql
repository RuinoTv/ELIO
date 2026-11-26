-- Pause booking writers and recheck active overlaps before running this entire file.
-- Run once, as a role allowed to alter public.bookings and create the new objects.
-- ALTER TABLE takes an exclusive lock; all statements below run in one transaction.
-- Only extension creation tolerates an existing object. Existing tables or the
-- exclusion constraint require inspection before executing this migration.
BEGIN;

CREATE EXTENSION IF NOT EXISTS btree_gist;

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
