"""Alembic builds the same tables the ORM expects, on new and existing databases."""
import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

from app.database import Base
from app.secrets_box import decrypt

API = Path(__file__).parent.parent
ROOT = API.parent.parent


def _upgrade(url, **env):
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=API, check=True,
                   env={**os.environ, "DATABASE_URL": url, **env}, capture_output=True, text=True)


def _fresh_database(name):
    base = create_engine(os.environ["TEST_DATABASE_URL"], isolation_level="AUTOCOMMIT")
    with base.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        connection.execute(text(f"CREATE DATABASE {name}"))
    url = base.url.set(database=name).render_as_string(hide_password=False)
    base.dispose()
    return url


def _shape(engine):
    inspector = inspect(engine)
    return {
        table: {c["name"]: (c["nullable"]) for c in inspector.get_columns(table)}
        for table in Base.metadata.tables
    }


def test_empty_database_matches_the_models():
    url = _fresh_database("salon_migration_new")
    _upgrade(url)
    _upgrade(url)  # running again changes nothing
    engine = create_engine(url)
    database = _shape(engine)
    engine.dispose()
    for name, table in Base.metadata.tables.items():
        assert set(database[name]) >= {c.name for c in table.columns}, name


def test_existing_installation_upgrades_and_keeps_its_data():
    url = _fresh_database("salon_migration_old")
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.exec_driver_sql((ROOT / "database/schema.sql").read_text(encoding="utf-8"))
        connection.exec_driver_sql((ROOT / "database/seed.sql").read_text(encoding="utf-8"))
        connection.exec_driver_sql("""
            INSERT INTO customers (name, phone, email) VALUES ('Old', '+919000000000', 'old@example.com');
            INSERT INTO appointments (customer_id, stylist_id, start_at, end_at, total_amount)
            SELECT c.id, s.id, now() + interval '1 day', now() + interval '1 day 1 hour', 500
            FROM customers c, stylists s LIMIT 1;
        """)
    _upgrade(url, OPENAI_API_KEY="sk-from-env")
    with engine.connect() as connection:
        assert connection.execute(text("SELECT contact_email FROM appointments")).scalar() == "old@example.com"
        # The single salon became the first of many, and owns everything.
        [salon] = connection.execute(text("SELECT id, name, openai_key_encrypted FROM salons")).all()
        assert salon.name == "The Style Studio" and decrypt(salon.openai_key_encrypted) == "sk-from-env"
        for table in ("appointments", "customers", "services", "stylists", "staff_services", "staff_schedules"):
            assert connection.execute(text(f"SELECT DISTINCT salon_id FROM {table}")).scalars().all() == [salon.id]
    engine.dispose()
