-- Proposed migration. Apply only after approval, before deploying the matching app.
BEGIN;
ALTER TABLE public.elio_users
    ADD COLUMN must_change_password boolean NOT NULL DEFAULT false,
    ADD COLUMN session_version bigint NOT NULL DEFAULT 0;
COMMIT;
