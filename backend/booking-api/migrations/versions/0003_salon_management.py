"""Salon holidays, staff notes, admin users and audit trail (5.5, 5.6)."""
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.execute("""
    CREATE TABLE salon_holidays (day DATE PRIMARY KEY, name VARCHAR(120) NOT NULL);
    ALTER TABLE customers ADD COLUMN staff_notes TEXT;
    ALTER TABLE appointments DROP CONSTRAINT appointments_status_check;
    ALTER TABLE appointments ADD CONSTRAINT appointments_status_check
        CHECK (status IN ('PENDING', 'CONFIRMED', 'CANCELLED', 'COMPLETED', 'NO_SHOW'));
    CREATE TABLE admin_users (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        username VARCHAR(60) NOT NULL UNIQUE,
        password_hash VARCHAR(200) NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    CREATE TABLE admin_audit (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        actor VARCHAR(60) NOT NULL,
        action VARCHAR(60) NOT NULL,
        target VARCHAR(120),
        details JSONB,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    CREATE INDEX ix_admin_audit_created ON admin_audit (created_at DESC);
    """)
