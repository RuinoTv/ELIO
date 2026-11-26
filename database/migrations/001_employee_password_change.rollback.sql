-- Roll back the app and stop all clients. Disable or rotate any outstanding
-- temporary credentials before dropping the metadata that identifies them.
BEGIN;
ALTER TABLE public.elio_users
    DROP COLUMN must_change_password,
    DROP COLUMN session_version;
COMMIT;
