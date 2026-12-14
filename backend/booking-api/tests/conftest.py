"""Integration tests require a disposable PostgreSQL database via TEST_DATABASE_URL.

The schema is built by the real migrations, so row-level security is in force.
The seeded salon is the one tests work in unless they create another.
"""
import os
import subprocess
import sys
from pathlib import Path

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
if not TEST_DATABASE_URL:
    raise RuntimeError("Set TEST_DATABASE_URL to a dedicated disposable PostgreSQL database")
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

os.environ.setdefault("API_KEY", os.environ["API_KEY"])
os.environ.setdefault("SALON_TIMEZONE", "Asia/Kolkata")
os.environ.setdefault("SETTINGS_ENCRYPTION_KEY", "test-encryption-key")
# The suite makes many writes from one client; limiter behaviour has its own tests.
os.environ.setdefault("MUTATION_RATE_LIMIT_PER_MINUTE", "10000")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.database import engine, salon_session
from app.main import app

API = Path(__file__).parent.parent


def _alembic(revision):
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", revision], cwd=API, check=True,
                   env={**os.environ, "OPENAI_API_KEY": ""})


def salon_id():
    with engine.connect() as connection:
        return connection.execute(text("SELECT id FROM salons ORDER BY created_at LIMIT 1")).scalar()


def db_session():
    """What a request for the seeded salon would see."""
    return salon_session(salon_id())


def _empty_schema():
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def database_schema():
    _empty_schema()
    _alembic("0001")
    seed_sql = (API / "../../database/seed.sql").read_text(encoding="utf-8")
    with engine.begin() as connection:
        connection.exec_driver_sql(seed_sql)
    _alembic("head")
    yield
    _empty_schema()


@pytest.fixture
def client(database_schema):
    with TestClient(app, headers={"X-Salon-ID": str(salon_id())}) as test_client:
        yield test_client


@pytest.fixture
def headers():
    return {"X-API-Key":os.environ["API_KEY"]}

@pytest.fixture(autouse=True)
def clean_test_data(database_schema):
    """
    Clear transactional data before each test.
    Preserve seeded services, stylists and schedules.
    """
    with engine.begin() as connection:
        connection.execute(text("""
            TRUNCATE TABLE
                appointments,
                pending_actions,
                customers,
                outbox_events
            RESTART IDENTITY CASCADE
        """))
