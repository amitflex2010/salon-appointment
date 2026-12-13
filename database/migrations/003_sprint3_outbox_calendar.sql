-- Apply once to an existing Sprint 1/2 database.
ALTER TABLE appointments ADD COLUMN IF NOT EXISTS calendar_event_id TEXT;
ALTER TABLE outbox_events ADD COLUMN IF NOT EXISTS locked_until TIMESTAMPTZ;
ALTER TABLE outbox_events ADD COLUMN IF NOT EXISTS last_error TEXT;
CREATE INDEX IF NOT EXISTS ix_outbox_claimable
    ON outbox_events(status, next_attempt_at, created_at);
