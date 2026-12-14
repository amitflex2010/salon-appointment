"""Customer verification and profile (5.3)."""
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.execute("""
    ALTER TABLE appointments ADD COLUMN contact_email VARCHAR(255);
    -- The first address each booking was emailed at; otherwise the customer's.
    UPDATE appointments a SET contact_email = COALESCE(
        (SELECT n.recipient FROM notifications n WHERE n.appointment_id = a.id ORDER BY n.created_at LIMIT 1),
        (SELECT NULLIF(c.email, '') FROM customers c WHERE c.id = a.customer_id));
    CREATE INDEX ix_appointments_contact_email ON appointments (lower(contact_email));

    CREATE TABLE customer_profiles (
        customer_id UUID NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
        email VARCHAR(255) NOT NULL,
        preferred_stylist_id UUID REFERENCES stylists(id) ON DELETE SET NULL,
        notes TEXT,
        marketing_consent BOOLEAN NOT NULL DEFAULT false,
        consent_at TIMESTAMPTZ,
        PRIMARY KEY (customer_id, email)
    );
    CREATE TABLE verification_codes (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        phone VARCHAR(20) NOT NULL,
        email VARCHAR(255) NOT NULL,
        code_hash VARCHAR(64),
        attempts INTEGER NOT NULL DEFAULT 0,
        expires_at TIMESTAMPTZ NOT NULL,
        consumed_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    CREATE INDEX ix_verification_codes_email ON verification_codes (email, created_at DESC);

    ALTER TABLE notifications ALTER COLUMN appointment_id DROP NOT NULL;
    ALTER TABLE notifications ADD COLUMN body TEXT;
    ALTER TABLE notifications DROP CONSTRAINT notifications_kind_check;
    ALTER TABLE notifications ADD CONSTRAINT notifications_kind_check
        CHECK (kind IN ('CONFIRMATION', 'RESCHEDULE', 'CANCELLATION', 'REMINDER', 'VERIFICATION'));
    """)
