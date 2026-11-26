-- Pause reservation writers and run this entire file in one transaction.
-- Populated reservation tables must be preserved; the guard aborts this rollback.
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
-- Retain btree_gist: it may have existed before migration 002 or have other users.
-- Removing the extension requires a separate dependency and ownership review.
