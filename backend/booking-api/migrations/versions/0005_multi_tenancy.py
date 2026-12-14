"""Many salons in one database.

Every tenant table gets a salon_id, and row-level security limits the
application role to the salon named in the `app.salon_id` setting. With no salon
set it sees nothing. Composite foreign keys stop a row in one salon pointing at a
row in another (foreign-key checks ignore row-level security).

The existing data becomes the first salon.
"""
import os
import uuid

from alembic import op
from sqlalchemy import text

from app.secrets_box import encrypt

revision = "0005"
down_revision = "0004"

TABLES = ("customers", "services", "stylists", "staff_services", "staff_schedules", "staff_leaves",
          "appointments", "appointment_services", "outbox_events", "pending_actions", "notifications",
          "customer_profiles", "verification_codes", "salon_holidays", "admin_users")


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("""
    CREATE TABLE salons (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        name VARCHAR(160) NOT NULL,
        timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Kolkata',
        currency VARCHAR(3) NOT NULL DEFAULT 'INR',
        slot_interval_minutes INTEGER NOT NULL DEFAULT 30 CHECK (slot_interval_minutes > 0),
        is_active BOOLEAN NOT NULL DEFAULT true,
        sender_name VARCHAR(120),
        reply_to VARCHAR(255),
        calendar_id VARCHAR(300),
        openai_key_encrypted TEXT,
        llm_model VARCHAR(80),
        chat_limit_per_minute INTEGER CHECK (chat_limit_per_minute > 0),
        booking_limit_per_minute INTEGER CHECK (booking_limit_per_minute > 0),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    CREATE UNIQUE INDEX ux_salons_name ON salons (lower(name));
    CREATE UNIQUE INDEX ux_salons_calendar ON salons (lower(calendar_id));

    CREATE TABLE platform_users (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        username VARCHAR(60) NOT NULL UNIQUE,
        password_hash VARCHAR(200) NOT NULL,
        must_change_password BOOLEAN NOT NULL DEFAULT false,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    ALTER TABLE admin_users ADD COLUMN must_change_password BOOLEAN NOT NULL DEFAULT false;

    CREATE FUNCTION app_salon_id() RETURNS uuid LANGUAGE sql STABLE AS
        $$ SELECT nullif(current_setting('app.salon_id', true), '')::uuid $$;
    """)

    for table in (*TABLES, "admin_audit"):
        op.execute(f"ALTER TABLE {table} ADD COLUMN salon_id UUID REFERENCES salons(id)")

    _first_salon(bind)

    for table in TABLES:
        op.execute(f"""
        ALTER TABLE {table} ALTER COLUMN salon_id SET NOT NULL;
        ALTER TABLE {table} ALTER COLUMN salon_id SET DEFAULT app_salon_id();
        CREATE INDEX ix_{table}_salon ON {table} (salon_id);
        ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
        CREATE POLICY salon_isolation ON {table}
            USING (salon_id = app_salon_id()) WITH CHECK (salon_id = app_salon_id());
        """)
    # An empty salon_id marks the platform administrator's own actions.
    op.execute("""
    ALTER TABLE admin_audit ALTER COLUMN salon_id SET DEFAULT app_salon_id();
    CREATE INDEX ix_admin_audit_salon ON admin_audit (salon_id, created_at DESC);
    ALTER TABLE admin_audit ENABLE ROW LEVEL SECURITY;
    CREATE POLICY salon_isolation ON admin_audit
        USING (salon_id IS NOT DISTINCT FROM app_salon_id())
        WITH CHECK (salon_id IS NOT DISTINCT FROM app_salon_id());
    """)

    # What used to be unique everywhere is now unique within a salon.
    op.execute("""
    ALTER TABLE customers DROP CONSTRAINT customers_phone_key;
    ALTER TABLE customers ADD CONSTRAINT customers_salon_phone_key UNIQUE (salon_id, phone);
    ALTER TABLE services DROP CONSTRAINT services_name_key;
    ALTER TABLE services ADD CONSTRAINT services_salon_name_key UNIQUE (salon_id, name);
    ALTER TABLE stylists DROP CONSTRAINT stylists_email_key;
    ALTER TABLE stylists ADD CONSTRAINT stylists_salon_email_key UNIQUE (salon_id, email);
    ALTER TABLE appointments DROP CONSTRAINT appointments_idempotency_key_key;
    ALTER TABLE appointments ADD CONSTRAINT appointments_salon_idempotency_key UNIQUE (salon_id, idempotency_key);
    ALTER TABLE admin_users DROP CONSTRAINT admin_users_username_key;
    ALTER TABLE admin_users ADD CONSTRAINT admin_users_salon_username_key UNIQUE (salon_id, username);
    ALTER TABLE salon_holidays DROP CONSTRAINT salon_holidays_pkey;
    ALTER TABLE salon_holidays ADD PRIMARY KEY (salon_id, day);

    ALTER TABLE customers ADD CONSTRAINT customers_salon_id_key UNIQUE (salon_id, id);
    ALTER TABLE services ADD CONSTRAINT services_salon_id_key UNIQUE (salon_id, id);
    ALTER TABLE stylists ADD CONSTRAINT stylists_salon_id_key UNIQUE (salon_id, id);
    ALTER TABLE appointments ADD CONSTRAINT appointments_salon_id_key UNIQUE (salon_id, id);
    """)
    for table, column, target, action in (
            ("staff_services", "stylist_id", "stylists", "ON DELETE CASCADE"),
            ("staff_services", "service_id", "services", ""),
            ("staff_schedules", "stylist_id", "stylists", "ON DELETE CASCADE"),
            ("staff_leaves", "stylist_id", "stylists", "ON DELETE CASCADE"),
            ("appointments", "stylist_id", "stylists", ""),
            ("appointments", "customer_id", "customers", ""),
            ("appointment_services", "appointment_id", "appointments", "ON DELETE CASCADE"),
            ("appointment_services", "service_id", "services", ""),
            ("pending_actions", "appointment_id", "appointments", ""),
            ("notifications", "appointment_id", "appointments", "ON DELETE CASCADE"),
            ("customer_profiles", "customer_id", "customers", "ON DELETE CASCADE"),
            ("customer_profiles", "preferred_stylist_id", "stylists", "ON DELETE SET NULL (preferred_stylist_id)")):
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_same_salon "
                   f"FOREIGN KEY (salon_id, {column}) REFERENCES {target} (salon_id, id) {action}")

    op.execute("ALTER TABLE stylists DROP COLUMN google_calendar_id; DROP TABLE salon_settings;")

    # The role the application switches to for every request. It owns nothing, so
    # row-level security applies to it.
    op.execute("""
    DO $$ BEGIN
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'salon_app') THEN
            CREATE ROLE salon_app NOLOGIN;
        END IF;
    END $$;
    GRANT salon_app TO CURRENT_USER;
    GRANT USAGE ON SCHEMA public TO salon_app;
    """)
    granted = ", ".join((*TABLES, "admin_audit", "platform_users"))
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {granted} TO salon_app")
    op.execute("GRANT SELECT, INSERT, UPDATE ON salons TO salon_app")


def _first_salon(bind) -> None:
    """Move an existing single-salon installation into its own salon."""
    settings_row = bind.execute(text(
        "SELECT name, timezone, slot_interval_minutes FROM salon_settings WHERE id = 1")).first()
    has_data = bind.execute(text(
        "SELECT EXISTS (SELECT 1 FROM stylists) OR EXISTS (SELECT 1 FROM services) "
        "OR EXISTS (SELECT 1 FROM customers) OR EXISTS (SELECT 1 FROM admin_users)")).scalar()
    if not settings_row and not has_data:
        return
    name, zone, interval = settings_row or ("My salon", os.getenv("SALON_TIMEZONE", "Asia/Kolkata"), 30)

    # One shared calendar in use becomes the salon's calendar; several cannot be merged.
    calendars = bind.execute(text(
        "SELECT DISTINCT google_calendar_id FROM stylists "
        "WHERE google_calendar_id NOT IN ('', 'primary')")).scalars().all()
    api_key = os.getenv("OPENAI_API_KEY")
    salon_id = uuid.uuid4()
    bind.execute(text(
        "INSERT INTO salons (id, name, timezone, slot_interval_minutes, sender_name, calendar_id, "
        "openai_key_encrypted, llm_model) VALUES (:id, :name, :zone, :interval, :name, :calendar, :key, :model)"),
        {"id": salon_id, "name": name, "zone": zone, "interval": interval,
         "calendar": calendars[0] if len(calendars) == 1 else None,
         "key": encrypt(api_key) if api_key else None, "model": os.getenv("LLM_MODEL") or None})
    for table in (*TABLES, "admin_audit"):
        bind.execute(text(f"UPDATE {table} SET salon_id = :id"), {"id": salon_id})
