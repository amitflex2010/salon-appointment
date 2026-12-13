-- Sprint 5.4: customer email queue. Run after 007. Safe to run again.
CREATE TABLE IF NOT EXISTS notifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    appointment_id UUID NOT NULL REFERENCES appointments(id) ON DELETE CASCADE,
    kind VARCHAR(20) NOT NULL
        CHECK (kind IN ('CONFIRMATION', 'RESCHEDULE', 'CANCELLATION', 'REMINDER')),
    recipient VARCHAR(255) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'PROCESSING', 'SENT', 'FAILED', 'CANCELLED', 'SKIPPED')),
    due_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TIMESTAMPTZ,
    sent_at TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_notifications_due
    ON notifications(status, due_at) WHERE status IN ('PENDING', 'PROCESSING');
CREATE INDEX IF NOT EXISTS ix_notifications_appointment ON notifications(appointment_id);

-- Give already-booked future appointments a reminder 24 hours ahead.
INSERT INTO notifications (appointment_id, kind, recipient, due_at)
SELECT a.id, 'REMINDER', c.email, a.start_at - interval '24 hours'
FROM appointments a
JOIN customers c ON c.id = a.customer_id
WHERE a.status IN ('PENDING', 'CONFIRMED')
  AND c.email IS NOT NULL AND c.email <> ''
  AND a.start_at - interval '24 hours' > now()
  AND NOT EXISTS (SELECT 1 FROM notifications n WHERE n.appointment_id = a.id);
