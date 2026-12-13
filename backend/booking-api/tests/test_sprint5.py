from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import Appointment, OutboxEvent, PendingAction, Service, Stylist
from app.pending_actions import confirm_appointment_action
from app.phone import normalize_phone, same_phone
from app.services import DomainError

TZ = ZoneInfo("Asia/Kolkata")
PHONE = "9876500001"


def _catalog():
    with SessionLocal() as db:
        service = db.scalar(select(Service).where(Service.name == "Classic Haircut"))
        stylist = db.scalar(select(Stylist).where(Stylist.email == "priya@style-studio.example"))
        return str(service.id), str(stylist.id)


def _slot(days_ahead, hour=11):
    day = datetime.now(TZ).date() + timedelta(days=days_ahead)
    while day.isoweekday() > 6:
        day += timedelta(days=1)
    return datetime(day.year, day.month, day.day, hour, 0, tzinfo=TZ)


def _prepare_booking(client, headers, start_at, thread="sprint5-thread", phone=PHONE):
    service_id, stylist_id = _catalog()
    return client.post("/pending-actions/booking", headers=headers, json={
        "thread_id": thread, "customer_name": "Sprint Five", "customer_phone": phone,
        "service_ids": [service_id], "stylist_id": stylist_id, "start_at": start_at.isoformat(),
    })


def _confirm(client, headers, action, thread="sprint5-thread", path="confirm"):
    return client.post(f"/pending-actions/{action['action_id']}/{path}", headers=headers,
                       json={"thread_id": thread, "confirmation_token": action["confirmation_token"]})


def _book(client, headers, start_at, **kwargs):
    prepared = _prepare_booking(client, headers, start_at, **kwargs)
    assert prepared.status_code == 200, prepared.text
    confirmed = _confirm(client, headers, prepared.json(), kwargs.get("thread", "sprint5-thread"))
    assert confirmed.status_code == 200, confirmed.text
    return confirmed.json()["appointment"]


@pytest.mark.parametrize("raw", ["9876500001", "09876500001", "+91 98765-00001", "919876500001"])
def test_phone_forms_normalize_to_one(raw):
    assert normalize_phone(raw) == "+919876500001"


def test_invalid_phone_is_not_a_match():
    with pytest.raises(ValueError):
        normalize_phone("call me")
    assert not same_phone("call me", "call me")


def test_past_and_far_future_times_are_refused(client, headers):
    service_id, _ = _catalog()
    past = _slot(-7)
    assert _prepare_booking(client, headers, past).status_code == 409
    assert _prepare_booking(client, headers, _slot(200)).status_code == 409
    for when in (past, _slot(200)):
        slots = client.get("/availability", params={"date": when.date().isoformat(), "service_ids": service_id})
        assert slots.json() == []


def test_next_availability_starts_today_or_later(client):
    service_id, _ = _catalog()
    response = client.get("/availability/next", params={"from_date": "2000-01-01", "service_ids": service_id})
    assert response.status_code == 200, response.text
    days = response.json()
    assert days and len(days) <= 3
    assert days[0]["date"] >= datetime.now(TZ).date().isoformat()
    assert all(len(day["slots"]) <= 6 for day in days)


def test_lookup_needs_reference_and_matching_phone(client, headers):
    booked = _book(client, headers, _slot(9))

    def lookup(reference, phone):
        return client.post("/appointments/lookup", headers=headers,
                           json={"booking_reference": reference, "customer_phone": phone})

    found = lookup(booked["booking_reference"].lower(), "+91 98765 00001")
    assert found.status_code == 200, found.text
    assert found.json()["services"] == ["Classic Haircut"]
    assert found.json()["can_change"] is True
    assert found.json()["start_at"].endswith("+05:30")

    wrong_phone = lookup(booked["booking_reference"], "9000000000")
    unknown = lookup("0000000000", PHONE)
    assert wrong_phone.status_code == unknown.status_code == 404
    assert wrong_phone.json() == unknown.json()


def test_change_by_reference_and_phone(client, headers):
    booked = _book(client, headers, _slot(9))
    target = {"thread_id": "sprint5-thread", "booking_reference": booked["booking_reference"],
              "customer_phone": PHONE}

    wrong = client.post("/pending-actions/cancellation", headers=headers,
                        json={**target, "customer_phone": "9000000000"})
    assert wrong.status_code == 404

    # Overlaps its own current time, which must be allowed.
    moved = client.post("/pending-actions/reschedule", headers=headers,
                        json={**target, "new_start_at": _slot(9).replace(minute=30).isoformat()})
    assert moved.status_code == 200, moved.text
    assert moved.json()["summary"]["current"]["booking_reference"] == booked["booking_reference"]
    assert _confirm(client, headers, moved.json(), path="confirm-change").status_code == 200

    cancel = client.post("/pending-actions/cancellation", headers=headers, json=target)
    done = _confirm(client, headers, cancel.json(), path="confirm-change")
    assert done.json()["appointment_status"] == "CANCELLED"


def test_started_appointment_cannot_be_changed(client, headers):
    booked = _book(client, headers, _slot(9))
    with SessionLocal() as db:
        row = db.get(Appointment, UUID(booked["booking_id"]))
        row.start_at = datetime.now(TZ) - timedelta(hours=1)
        row.end_at = datetime.now(TZ)
        db.commit()
    response = client.post(f"/appointments/{booked['booking_id']}/cancel", headers=headers, json={})
    assert response.status_code == 409


def test_simultaneous_change_confirmations_apply_once(client, headers):
    booked = _book(client, headers, _slot(9))
    action = client.post("/pending-actions/reschedule", headers=headers, json={
        "thread_id": "sprint5-thread", "appointment_id": booked["booking_id"],
        "new_start_at": _slot(9, 14).isoformat(),
    }).json()
    barrier = Barrier(6)

    def confirm(_):
        with SessionLocal() as db:
            barrier.wait(timeout=15)
            return confirm_appointment_action(db, UUID(action["action_id"]), "sprint5-thread",
                                              action["confirmation_token"])["status"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert list(pool.map(confirm, range(6))) == ["EXECUTED"] * 6
    with SessionLocal() as db:
        events = db.scalar(select(func.count()).select_from(OutboxEvent).where(
            OutboxEvent.event_type == "APPOINTMENT_RESCHEDULED"))
    assert events == 1


def test_slot_taken_before_confirm_leaves_appointment_unchanged(client, headers):
    first = _book(client, headers, _slot(9))
    action = client.post("/pending-actions/reschedule", headers=headers, json={
        "thread_id": "sprint5-thread", "appointment_id": first["booking_id"],
        "new_start_at": _slot(9, 14).isoformat(),
    }).json()
    _book(client, headers, _slot(9, 14), thread="other-thread-99", phone="9876500002")

    assert _confirm(client, headers, action, path="confirm-change").status_code == 409
    with SessionLocal() as db:
        assert db.get(Appointment, UUID(first["booking_id"])).start_at == _slot(9)
        assert db.get(PendingAction, UUID(action["action_id"])).status == "PENDING"
