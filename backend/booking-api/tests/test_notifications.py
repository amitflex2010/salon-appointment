from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.database import SessionLocal
from app.models import Notification
from app.schemas import valid_email
from tests.test_sprint5 import PHONE, _catalog, _confirm, _slot


def _book(client, headers, email="asha@example.com", days=9):
    service_id, stylist_id = _catalog()
    prepared = client.post("/pending-actions/booking", headers=headers, json={
        "thread_id": "sprint5-thread", "customer_name": "Asha", "customer_phone": PHONE,
        "customer_email": email, "service_ids": [service_id], "stylist_id": stylist_id,
        "start_at": _slot(days).isoformat()})
    assert prepared.status_code == 200, prepared.text
    return _confirm(client, headers, prepared.json()).json()["appointment"]


def _rows():
    with SessionLocal() as db:
        return sorted((n.kind, n.status, n.recipient) for n in db.scalars(select(Notification)))


def _claim(client, headers):
    response = client.post("/internal/notifications/claim", headers=headers, json={})
    assert response.status_code == 200, response.text
    return response.json()["notifications"]


def test_booking_queues_confirmation_and_reminder(client, headers):
    booked = _book(client, headers)
    assert _rows() == [("CONFIRMATION", "PENDING", "asha@example.com"),
                       ("REMINDER", "PENDING", "asha@example.com")]
    [message] = _claim(client, headers)  # the reminder is not due yet
    assert message["to"] == "asha@example.com"
    assert booked["booking_reference"] in message["text"]
    assert _claim(client, headers) == []  # leased
    for _ in range(2):
        sent = client.post(f"/internal/notifications/{message['id']}/sent", headers=headers)
        assert sent.json() == {"status": "SENT"}


def test_no_email_queues_nothing(client, headers):
    _book(client, headers, email=None)
    assert _rows() == []


def test_cancellation_replaces_unsent_mail_and_keeps_the_original_address(client, headers):
    first = _book(client, headers)
    # Same phone, different address: must not redirect the first appointment's mail.
    _book(client, headers, email="other@example.com", days=12)
    response = client.post(f"/appointments/{first['booking_id']}/cancel", headers=headers, json={})
    assert response.status_code == 200
    with SessionLocal() as db:
        rows = sorted((n.kind, n.status, n.recipient) for n in db.scalars(
            select(Notification).where(Notification.appointment_id == first["booking_id"])))
    assert rows == [("CANCELLATION", "PENDING", "asha@example.com"),
                    ("CONFIRMATION", "CANCELLED", "asha@example.com"),
                    ("REMINDER", "CANCELLED", "asha@example.com")]


def test_failed_send_is_retried_later_then_given_up(client, headers):
    _book(client, headers)
    for attempt in range(1, 6):
        [message] = _claim(client, headers)
        assert message["attempts"] == attempt
        result = client.post(f"/internal/notifications/{message['id']}/failed", headers=headers,
                             json={"error": "smtp down"}).json()
        assert result["status"] == ("PENDING" if attempt < 5 else "FAILED")
        assert _claim(client, headers) == []
        with SessionLocal() as db:
            row = db.get(Notification, message["id"])
            row.due_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.commit()


@pytest.mark.parametrize("bad", ["a@b.com,c@d.com", "a@b.com\nBcc: x@y.com", "not-an-email"])
def test_email_cannot_add_recipients(bad):
    with pytest.raises(ValueError):
        valid_email(bad)
