"""Integration tests require a disposable PostgreSQL database via TEST_DATABASE_URL."""
import os

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
if not TEST_DATABASE_URL:
    raise RuntimeError("Set TEST_DATABASE_URL to a dedicated disposable PostgreSQL database")
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

os.environ.setdefault("API_KEY", os.environ["API_KEY"])
os.environ.setdefault("SALON_TIMEZONE", "Asia/Kolkata")
# The suite makes many writes from one client; limiter behaviour has its own tests.
os.environ.setdefault("MUTATION_RATE_LIMIT_PER_MINUTE", "10000")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.database import Base, engine
from app.main import app


@pytest.fixture(scope="session", autouse=True)
def database_schema():
    with engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist"))
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    seed_sql = open(os.path.join(os.path.dirname(__file__), "../../../database/seed.sql"), encoding="utf-8").read()
    raw = engine.raw_connection()
    try:
        cursor = raw.cursor()
        cursor.execute(seed_sql)
        raw.commit()
        cursor.close()
    finally:
        raw.close()
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    with TestClient(app) as test_client:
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