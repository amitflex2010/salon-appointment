from datetime import datetime, timedelta
from uuid import UUID

from app.database import SessionLocal
from app.models import Appointment
from tests.test_sprint5 import TZ, _book, _slot


def _claim(client, headers):
    response = client.post("/internal/outbox/claim", headers=headers, json={"batch_size": 20})
    assert response.status_code == 200, response.text
    return response.json()["events"]


def test_booking_asks_for_an_upsert_with_a_predictable_id(client, headers):
    booked = _book(client, headers, _slot(9))
    [event] = _claim(client, headers)
    calendar = event["calendar"]
    assert calendar["action"] == "upsert" and calendar["calendar_id"] == "primary"
    assert calendar["event_id"] == UUID(booked["booking_id"]).hex
    assert calendar["body"]["start"]["dateTime"] == _slot(9).isoformat()
    assert booked["booking_reference"] in calendar["body"]["description"]


def test_every_event_reflects_the_current_state(client, headers):
    booked = _book(client, headers, _slot(9))
    client.post(f"/appointments/{booked['booking_id']}/cancel", headers=headers, json={})
    # The older "confirmed" event must not re-create a cancelled appointment.
    assert [event["calendar"]["action"] for event in _claim(client, headers)] == ["delete", "delete"]


def test_finished_appointments_are_left_alone(client, headers):
    booked = _book(client, headers, _slot(9))
    with SessionLocal() as db:
        row = db.get(Appointment, UUID(booked["booking_id"]))
        row.start_at = datetime.now(TZ) - timedelta(hours=2)
        row.end_at = datetime.now(TZ) - timedelta(hours=1)
        db.commit()
    assert [event["calendar"] for event in _claim(client, headers)] == [{"action": "skip"}]
