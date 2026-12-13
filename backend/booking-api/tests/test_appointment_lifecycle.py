from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, func
from app.database import SessionLocal
from app.models import Service, Stylist, Appointment, PendingAction

TZ = ZoneInfo("Asia/Kolkata")


def _catalog():
    with SessionLocal() as db:
        service = db.scalar(select(Service).where(Service.name == "Classic Haircut"))
        stylist = db.scalar(select(Stylist).where(Stylist.email == "priya@style-studio.example"))
        return str(service.id), str(stylist.id)


def _weekday_slot(days_ahead: int, hour: int = 11):
    value = datetime.now(TZ).date() + timedelta(days=days_ahead)
    while value.isoweekday() > 6:
        value += timedelta(days=1)
    return datetime(value.year, value.month, value.day, hour, 0, tzinfo=TZ)


def _prepare_booking(client, headers, thread):
    service_id, stylist_id = _catalog()
    response = client.post("/pending-actions/booking", headers=headers, json={
        "thread_id": thread, "customer_name": "Integration Customer",
        "customer_phone": "919900001234", "service_ids": [service_id],
        "stylist_id": stylist_id, "start_at": _weekday_slot(10).isoformat(),
    })
    assert response.status_code == 200, response.text
    return response.json()


def test_complete_booking_reschedule_cancel_lifecycle(client, headers):
    booking_action = _prepare_booking(client, headers, "integration-thread-001")
    confirm_payload = {"thread_id": "integration-thread-001",
                       "confirmation_token": booking_action["confirmation_token"]}
    booking_confirm = client.post(
        f"/pending-actions/{booking_action['action_id']}/confirm",
        headers=headers, json=confirm_payload)
    assert booking_confirm.status_code == 200, booking_confirm.text
    appointment_id = booking_confirm.json()["appointment"]["booking_id"]
    assert booking_confirm.json()["ok"] is True

    # Idempotent repeat confirmation returns the same appointment.
    replay = client.post(f"/pending-actions/{booking_action['action_id']}/confirm",
                         headers=headers, json=confirm_payload)
    assert replay.status_code == 200
    assert replay.json()["appointment"]["booking_id"] == appointment_id

    new_start = _weekday_slot(12, 13)
    reschedule = client.post("/pending-actions/reschedule", headers=headers, json={
        "thread_id": "integration-thread-001", "appointment_id": appointment_id,
        "new_start_at": new_start.isoformat(),
    })
    assert reschedule.status_code == 200, reschedule.text
    change_confirmation = {"thread_id": "integration-thread-001",
                           "confirmation_token": reschedule.json()["confirmation_token"]}
    moved = client.post(f"/pending-actions/{reschedule.json()['action_id']}/confirm-change",
                        headers=headers, json=change_confirmation)
    assert moved.status_code == 200, moved.text
    assert moved.json()["action_type"] == "RESCHEDULE"
    assert moved.json()["start_at"].startswith(new_start.astimezone(ZoneInfo("UTC")).isoformat()[:19])

    cancellation = client.post("/pending-actions/cancellation", headers=headers, json={
        "thread_id": "integration-thread-001", "appointment_id": appointment_id,
        "reason": "Customer requested cancellation",
    })
    assert cancellation.status_code == 200, cancellation.text
    cancelled = client.post(f"/pending-actions/{cancellation.json()['action_id']}/confirm-change",
                            headers=headers, json={
        "thread_id": "integration-thread-001",
        "confirmation_token": cancellation.json()["confirmation_token"],
    })
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["appointment_status"] == "CANCELLED"


def test_pending_action_rejects_cross_thread_confirmation(client, headers):
    action = _prepare_booking(client, headers, "integration-thread-002")
    response = client.post(f"/pending-actions/{action['action_id']}/confirm", headers=headers, json={
        "thread_id": "different-thread-999",
        "confirmation_token": action["confirmation_token"],
    })
    assert response.status_code == 403


def test_pending_action_rejects_invalid_token(client, headers):
    action = _prepare_booking(client, headers, "integration-thread-003")
    response = client.post(f"/pending-actions/{action['action_id']}/confirm", headers=headers, json={
        "thread_id": "integration-thread-003", "confirmation_token": "x" * 40,
    })
    assert response.status_code == 403


def test_rejected_booking_cannot_be_confirmed(client, headers):
    action = _prepare_booking(client, headers, "integration-thread-004")
    confirmation = {"thread_id": "integration-thread-004",
                    "confirmation_token": action["confirmation_token"]}
    rejected = client.post(f"/pending-actions/{action['action_id']}/reject",
                           headers=headers, json=confirmation)
    assert rejected.status_code == 200
    replay = client.post(f"/pending-actions/{action['action_id']}/confirm",
                         headers=headers, json=confirmation)
    assert replay.status_code == 409
