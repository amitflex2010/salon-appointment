"""5.3: verification, profile, history and deletion."""
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, text

from app.database import SessionLocal, engine
from app.models import Appointment, Customer, Notification, Service, Stylist

TZ = ZoneInfo("Asia/Kolkata")
PHONE, MINE, OTHER = "+919876500002", "asha@example.com", "someone@example.com"


def _book(client, headers, email, days, key, hour=11):
    with SessionLocal() as db:
        service = db.scalar(select(Service).where(Service.name == "Classic Haircut"))
        stylist = db.scalar(select(Stylist).where(Stylist.email == "priya@style-studio.example"))
    day = datetime.now(TZ).date() + timedelta(days=days)
    start = datetime(day.year, day.month, day.day, hour, tzinfo=TZ)
    response = client.post("/appointments", headers=headers, json={
        "customer_name": "Asha", "customer_phone": PHONE, "customer_email": email,
        "service_ids": [str(service.id)], "stylist_id": str(stylist.id),
        "start_at": start.isoformat(), "idempotency_key": key})
    assert response.status_code == 201, response.text
    return response.json()


def _clear_codes():
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE verification_codes, notifications"))


def _code_mail(client, headers):
    claimed = client.post("/internal/notifications/claim", headers=headers, json={"batch_size": 50}).json()
    return [n for n in claimed["notifications"] if n["kind"] == "VERIFICATION"]


def _sign_in(client, headers, email=MINE):
    assert client.post("/account/code", json={"phone": PHONE, "email": email}).status_code == 202
    mail = _code_mail(client, headers)[-1]
    code = re.search(r"\b\d{6}\b", mail["text"]).group()
    client.post(f"/internal/notifications/{mail['id']}/sent", headers=headers)
    token = client.post("/account/verify", json={"phone": PHONE, "email": email, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}, code, mail


def test_code_unlocks_only_bookings_made_with_that_email(client, headers):
    _clear_codes()
    mine = _book(client, headers, MINE, 3, "account-key-1")
    _book(client, headers, OTHER, 4, "account-key-2")
    auth, code, mail = _sign_in(client, headers)
    assert mail["to"] == MINE

    account = client.get("/account/me", headers=auth).json()
    assert [a["booking_reference"] for a in account["upcoming"]] == [mine["booking_reference"]]
    # A sent code is neither kept nor reusable.
    with SessionLocal() as db:
        assert db.scalar(select(Notification.body).where(Notification.kind == "VERIFICATION")) is None
    assert client.post("/account/verify", json={"phone": PHONE, "email": MINE, "code": code}).status_code == 401


def test_unknown_email_gets_the_same_answer_and_no_mail(client, headers):
    _clear_codes()
    _book(client, headers, MINE, 3, "account-key-1")
    response = client.post("/account/code", json={"phone": PHONE, "email": "stranger@example.com"})
    assert response.status_code == 202
    assert _code_mail(client, headers) == []


def test_codes_and_guesses_are_limited(client, headers):
    _clear_codes()
    _book(client, headers, MINE, 3, "account-key-1")
    for _ in range(3):
        assert client.post("/account/code", json={"phone": PHONE, "email": MINE}).status_code == 202
    assert client.post("/account/code", json={"phone": PHONE, "email": MINE}).status_code == 429

    code = re.search(r"\b\d{6}\b", _code_mail(client, headers)[-1]["text"]).group()
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        assert client.post("/account/verify", json={"phone": PHONE, "email": MINE, "code": wrong}).status_code == 401
    assert client.post("/account/verify", json={"phone": PHONE, "email": MINE, "code": code}).status_code == 401


def test_account_needs_a_valid_token(client):
    assert client.get("/account/me").status_code == 401
    assert client.get("/account/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_preferences_are_saved_per_verified_email(client, headers):
    _clear_codes()
    _book(client, headers, MINE, 3, "account-key-1")
    _book(client, headers, OTHER, 4, "account-key-2")
    auth, *_ = _sign_in(client, headers)
    saved = client.patch("/account/me", headers=auth, json={"notes": "Short on the sides", "marketing_consent": True})
    assert saved.json()["preferences"]["notes"] == "Short on the sides"

    other, *_ = _sign_in(client, headers, OTHER)
    assert client.get("/account/me", headers=other).json()["preferences"]["notes"] is None


def test_deletion_erases_one_identity_and_keeps_the_other(client, headers):
    _clear_codes()
    mine = _book(client, headers, MINE, 3, "account-key-1")
    _book(client, headers, OTHER, 4, "account-key-2")
    auth, *_ = _sign_in(client, headers)
    assert client.delete("/account/me", headers=auth).status_code == 409  # still has an upcoming booking

    client.post(f"/appointments/{mine['id']}/cancel", headers=headers, json={})
    assert client.delete("/account/me", headers=auth).status_code == 200
    assert client.get("/account/me", headers=auth).status_code == 401
    with SessionLocal() as db:
        assert db.scalar(select(Customer.name).where(Customer.phone == PHONE)) == "Asha"
        assert db.get(Appointment, mine["id"]).contact_email is None


def test_deleting_the_last_identity_anonymises_the_customer(client, headers):
    _clear_codes()
    mine = _book(client, headers, MINE, 3, "account-key-1")
    auth, *_ = _sign_in(client, headers)
    client.post(f"/appointments/{mine['id']}/cancel", headers=headers, json={})
    assert client.delete("/account/me", headers=auth).status_code == 200
    with SessionLocal() as db:
        customer = db.scalar(select(Customer))
        assert customer.name == "Deleted customer" and customer.phone != PHONE and customer.email is None


def test_a_later_booking_without_email_is_not_mailed_to_the_stored_address(client, headers):
    _clear_codes()
    _book(client, headers, OTHER, 3, "account-key-1")
    second = _book(client, headers, None, 4, "account-key-2")
    with SessionLocal() as db:
        assert db.scalars(select(Notification).where(Notification.appointment_id == second["id"])).all() == []
