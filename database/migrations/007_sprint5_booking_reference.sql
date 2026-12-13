-- Sprint 5: short booking reference given to customers.
-- Run once against an existing salon database before deploying the Sprint 5 API.
-- Safe to run again.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

ALTER TABLE appointments ADD COLUMN IF NOT EXISTS booking_reference VARCHAR(12);
ALTER TABLE appointments
    ALTER COLUMN booking_reference SET DEFAULT upper(encode(gen_random_bytes(5), 'hex'));
UPDATE appointments
    SET booking_reference = upper(encode(gen_random_bytes(5), 'hex'))
    WHERE booking_reference IS NULL;
ALTER TABLE appointments ALTER COLUMN booking_reference SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_appointments_booking_reference
    ON appointments(booking_reference);
