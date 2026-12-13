CREATE TABLE IF NOT EXISTS pending_actions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id VARCHAR(100) NOT NULL,
    action_type VARCHAR(20) NOT NULL CHECK (action_type IN ('BOOK')),
    action_payload JSONB NOT NULL,
    payload_hash VARCHAR(64) NOT NULL,
    confirmation_token_hash VARCHAR(64) NOT NULL,
    idempotency_key VARCHAR(120) NOT NULL UNIQUE,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING','EXECUTED','EXPIRED','REJECTED')),
    expires_at TIMESTAMPTZ NOT NULL,
    confirmed_at TIMESTAMPTZ,
    executed_at TIMESTAMPTZ,
    appointment_id UUID REFERENCES appointments(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_pending_actions_thread_status
    ON pending_actions(thread_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_pending_actions_expiry
    ON pending_actions(status, expires_at);
