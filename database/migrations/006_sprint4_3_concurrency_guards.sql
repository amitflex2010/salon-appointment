-- Sprint 4.3: database-enforced booking concurrency and idempotency.
-- Run against an existing salon database before deploying the updated API.
CREATE EXTENSION IF NOT EXISTS btree_gist;

-- Fail the migration rather than silently changing existing appointments if
-- historical active overlaps are present. Resolve those rows before retrying.
ALTER TABLE appointments
    DROP CONSTRAINT IF EXISTS no_stylist_double_booking;

ALTER TABLE appointments
    ADD CONSTRAINT no_stylist_double_booking
    EXCLUDE USING gist (
        stylist_id WITH =,
        tstzrange(start_at, end_at, '[)') WITH &&
    )
    WHERE (status IN ('PENDING', 'CONFIRMED'));

-- The schema already declares idempotency_key UNIQUE for new databases.
-- This index upgrades databases created before that constraint existed.
CREATE UNIQUE INDEX IF NOT EXISTS ux_appointments_idempotency_key
    ON appointments(idempotency_key)
    WHERE idempotency_key IS NOT NULL;
