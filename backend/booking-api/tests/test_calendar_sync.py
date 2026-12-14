from datetime import datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text

from app.database import engine
from app.models import Appointment
from tests.test_sprint5 import TZ, _book, _slot
from conftest import db_session


def _set_calendar(value):
    with engine.begin() as connection:
        connection.execute(text("UPDATE salons SET calendar_id = :value"), {"value": value})


@pytest.fixture(autouse=True)
def salon_calendar():
    _set_calendar("studio@group.calendar.google.com")
    yield
    _set_calendar(None)


def test_salon_without_a_calendar_is_not_synced(client, headers):
    _set_calendar(None)
    _book(client, headers, _slot(9))
    assert [event["calendar"] for event in _claim(client, headers)] == [{"action": "skip"}]


def _claim(client, headers):
    response = client.post("/internal/outbox/claim", headers=headers, json={"batch_size": 20})
    assert response.status_code == 200, response.text
    return response.json()["events"]


def test_booking_asks_for_an_upsert_with_a_predictable_id(client, headers):
    booked = _book(client, headers, _slot(9))
    [event] = _claim(client, headers)
    calendar = event["calendar"]
    assert calendar["action"] == "upsert" and calendar["calendar_id"] == "studio@group.calendar.google.com"
    assert calendar["event_id"] == UUID(booked["booking_id"]).hex
    assert calendar["body"]["start"]["dateTime"] == _slot(9).isoformat()
    assert booked["booking_reference"] in calendar["body"]["description"]
    assert calendar["body"]["summary"].startswith("The Style Studio: ")


def test_every_event_reflects_the_current_state(client, headers):
    booked = _book(client, headers, _slot(9))
    client.post(f"/appointments/{booked['booking_id']}/cancel", headers=headers, json={})
    # The older "confirmed" event must not re-create a cancelled appointment.
    assert [event["calendar"]["action"] for event in _claim(client, headers)] == ["delete", "delete"]


def test_finished_appointments_are_left_alone(client, headers):
    booked = _book(client, headers, _slot(9))
    with db_session() as db:
        row = db.get(Appointment, UUID(booked["booking_id"]))
        row.start_at = datetime.now(TZ) - timedelta(hours=2)
        row.end_at = datetime.now(TZ) - timedelta(hours=1)
        db.commit()
    assert [event["calendar"] for event in _claim(client, headers)] == [{"action": "skip"}]
