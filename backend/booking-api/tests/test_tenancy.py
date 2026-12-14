"""Several salons in one database: none can see or change another's data."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.admin import hash_password
from app.database import SessionLocal, engine, salon_session
from app.models import Appointment, Customer, PlatformUser, Service, StaffService, Stylist
from conftest import salon_id

TZ = ZoneInfo("Asia/Kolkata")
PASSWORD = "correct horse battery"
OTHER = "Glow Salon"


@pytest.fixture(autouse=True)
def only_the_seeded_salon_survives():
    """Removes the salons and platform logins a test creates."""
    first = salon_id()

    def clean():
        with engine.begin() as connection:
            for table in ("admin_audit", "admin_users", "staff_services", "staff_schedules", "staff_leaves",
                          "salon_holidays", "stylists", "services"):
                connection.execute(text(f"DELETE FROM {table} WHERE salon_id <> :first"), {"first": first})
            connection.execute(text("TRUNCATE platform_users, notifications, verification_codes"))
            connection.execute(text("DELETE FROM admin_audit; DELETE FROM admin_users"))
            connection.execute(text("DELETE FROM salons WHERE id <> :first"), {"first": first})

    yield
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE appointments, pending_actions, customers, outbox_events CASCADE"))
    clean()


def _platform(client):
    with SessionLocal() as db:
        db.add(PlatformUser(username="root", password_hash=hash_password(PASSWORD)))
        db.commit()
    token = client.post("/platform/login", json={"username": "root", "password": PASSWORD}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _staff(client, platform, salon, username="owner"):
    """The super admin makes a login; its owner replaces the temporary password."""
    created = client.post(f"/platform/salons/{salon}/users", headers=platform, json={"username": username}).json()
    temporary = created["temporary_password"]
    session = client.post("/admin/login", json={
        "salon_id": str(salon), "username": username, "password": temporary}).json()
    assert session["must_change_password"]
    auth = {"Authorization": f"Bearer {session['token']}"}
    assert client.get("/admin/services", headers=auth).status_code == 403
    changed = client.post("/admin/password", headers=auth,
                          json={"current_password": temporary, "new_password": PASSWORD})
    assert changed.status_code == 200, changed.text
    # The old token ended with the old password.
    assert client.get("/admin/services", headers=auth).status_code == 401
    return {"Authorization": f"Bearer {changed.json()['token']}"}


@pytest.fixture
def two(client):
    """The seeded salon and a second one, each with its own staff login."""
    platform = _platform(client)
    other = client.post("/platform/salons", headers=platform, json={"name": OTHER, "timezone": "Europe/London",
                                                                   "currency": "GBP"}).json()["id"]
    first = str(salon_id())
    return {"platform": platform, "first": first, "other": other,
            "first_staff": _staff(client, platform, first), "other_staff": _staff(client, platform, other)}


def _book(client, headers, salon, key="tenancy-key-1", phone="+919876500099"):
    with salon_session(salon) as db:
        service = db.scalar(select(Service).where(Service.name == "Classic Haircut"))
        stylist = db.scalar(select(Stylist).where(Stylist.email == "priya@style-studio.example"))
    day = datetime.now(TZ).date() + timedelta(days=3)
    return client.post("/appointments", headers={**headers, "X-Salon-ID": str(salon)}, json={
        "customer_name": "Asha", "customer_phone": phone, "customer_email": "asha@example.com",
        "service_ids": [str(service.id)], "stylist_id": str(stylist.id),
        "start_at": datetime(day.year, day.month, day.day, 11, tzinfo=TZ).isoformat(), "idempotency_key": key})


def test_new_salon_starts_empty_and_each_sees_only_its_own(client, headers, two):
    booked = _book(client, headers, two["first"]).json()
    mine, theirs = two["first_staff"], two["other_staff"]
    assert client.get("/admin/services", headers=theirs).json() == []
    assert client.get("/admin/stylists", headers=theirs).json() == []
    assert client.get("/admin/customers", headers=theirs).json() == []
    assert client.get("/services", headers={"X-Salon-ID": two["other"]}).json() == []
    assert len(client.get("/admin/services", headers=mine).json()) == 5
    assert [c["name"] for c in client.get("/admin/customers", headers=mine).json()] == ["Asha"]

    day = datetime.fromisoformat(booked["start_at"]).date().isoformat()
    path = f"/admin/appointments?from={day}&to={day}"
    assert len(client.get(path, headers=mine).json()) == 1
    assert client.get(path, headers=theirs).json() == []


def test_another_salons_records_cannot_be_read_or_changed_by_id(client, headers, two):
    booked = _book(client, headers, two["first"]).json()
    theirs = two["other_staff"]
    other_header = {**headers, "X-Salon-ID": two["other"]}
    with salon_session(two["first"]) as db:
        stylist = db.scalar(select(Stylist))
        service = db.scalar(select(Service))
        customer = db.scalar(select(Customer))

    assert client.get(f"/appointments/{booked['id']}", headers=other_header).status_code == 404
    assert client.post(f"/appointments/{booked['id']}/cancel", headers=other_header, json={}).status_code == 404
    assert client.post("/appointments/lookup", headers=other_header, json={
        "booking_reference": booked["booking_reference"], "customer_phone": "+919876500099"}).status_code == 404
    assert client.post(f"/admin/appointments/{booked['id']}/status", headers=theirs,
                       json={"status": "CANCELLED"}).status_code == 404
    assert client.get(f"/admin/customers/{customer.id}", headers=theirs).status_code == 404
    assert client.put(f"/admin/stylists/{stylist.id}", headers=theirs, json={"name": "Taken"}).status_code == 404
    assert client.put(f"/admin/services/{service.id}", headers=theirs, json={
        "name": "Taken", "category": "Hair", "duration_minutes": 30, "price": 1}).status_code == 404
    # A salon header cannot override the salon in a staff token.
    assert client.get("/admin/services", headers={**theirs, "X-Salon-ID": two["first"]}).json() == []


def test_a_new_salon_cannot_point_at_another_salons_service(client, two):
    with salon_session(two["first"]) as db:
        service = db.scalar(select(Service))
    stylist = client.post("/admin/stylists", headers=two["other_staff"], json={"name": "Sam"}).json()
    response = client.put(f"/admin/stylists/{stylist['id']}/services", headers=two["other_staff"],
                          json={"service_ids": [str(service.id)]})
    assert response.status_code == 409


def test_the_database_refuses_cross_salon_access_even_without_filters(client, headers, two):
    assert _book(client, headers, two["first"]).status_code == 201
    with SessionLocal() as db:  # no salon: nothing is visible
        assert db.scalars(select(Appointment)).all() == []
        assert db.scalars(select(Customer)).all() == []
    with salon_session(two["other"]) as db:
        assert db.scalars(select(Appointment)).all() == []
        db.execute(text("UPDATE appointments SET status = 'CANCELLED'"))
        db.commit()
        with pytest.raises(ProgrammingError):  # writing into another salon
            db.add(Service(salon_id=two["first"], name="Planted", category="x", duration_minutes=10,
                           buffer_minutes=0, price=1))
            db.commit()
        db.rollback()
        with salon_session(two["first"]) as mine:
            service_id = mine.scalar(select(Service.id))
        with pytest.raises(IntegrityError):  # pointing at another salon's row
            sam = Stylist(name="Sam")
            db.add(sam)
            db.flush()
            db.add(StaffService(stylist_id=sam.id, service_id=service_id))
            db.commit()
    with salon_session(two["first"]) as db:
        assert db.scalar(select(Appointment.status)) == "CONFIRMED"


def test_salons_may_share_usernames_phones_and_service_names(client, headers, two):
    assert client.post("/admin/services", headers=two["other_staff"], json={
        "name": "Classic Haircut", "category": "Hair", "duration_minutes": 30, "price": 20}).status_code == 201
    assert _book(client, headers, two["first"]).status_code == 201
    with salon_session(two["other"]) as db:
        db.add(Customer(name="Asha", phone="+919876500099"))
        db.commit()


def test_login_for_one_salon_does_not_work_at_another(client, two):
    client.post(f"/platform/salons/{two['first']}/users", headers=two["platform"], json={"username": "only-first"})
    response = client.post("/admin/login", json={
        "salon_id": two["other"], "username": "only-first", "password": PASSWORD})
    assert response.status_code == 401


def test_platform_and_staff_sessions_are_not_interchangeable(client, headers, two):
    assert client.get("/platform/salons", headers=two["first_staff"]).status_code == 401
    assert client.get("/platform/salons", headers=headers).status_code == 401
    assert client.get("/admin/services", headers=two["platform"]).status_code == 401
    assert client.get("/admin/customers", headers=two["platform"]).status_code == 401


def test_deactivating_a_salon_closes_it(client, two):
    assert client.put(f"/platform/salons/{two['other']}", headers=two["platform"],
                      json={"name": OTHER, "is_active": False}).status_code == 200
    assert [s["name"] for s in client.get("/salons").json()] == ["The Style Studio"]
    assert client.get("/services", headers={"X-Salon-ID": two["other"]}).status_code == 404
    assert client.get("/admin/services", headers=two["other_staff"]).status_code == 404


def test_openai_key_is_stored_encrypted_and_never_returned(client, headers, two):
    saved = client.put(f"/platform/salons/{two['other']}", headers=two["platform"],
                       json={"name": OTHER, "openai_api_key": "sk-secret-value", "llm_model": "gpt-4o-mini"})
    assert saved.json()["has_openai_key"] and "sk-secret-value" not in saved.text
    with engine.connect() as connection:
        stored = connection.execute(text("SELECT openai_key_encrypted FROM salons WHERE name = :n"), {"n": OTHER}).scalar()
    assert stored and "sk-secret" not in stored
    assert "sk-secret" not in str(client.get("/salons").json())
    other = {"X-Salon-ID": two["other"]}
    assert client.get("/internal/salons/current/chat", headers=other).status_code == 401
    agent = client.get("/internal/salons/current/chat", headers={**headers, **other}).json()
    assert agent["openai_api_key"] == "sk-secret-value"
    # Saving other details keeps the key; an empty string removes it.
    kept = client.put(f"/platform/salons/{two['other']}", headers=two["platform"], json={"name": OTHER}).json()
    assert kept["has_openai_key"]
    removed = client.put(f"/platform/salons/{two['other']}", headers=two["platform"],
                         json={"name": OTHER, "openai_api_key": ""}).json()
    assert not removed["has_openai_key"]


def test_calendars_cannot_be_shared_between_salons(client, two):
    put = lambda who, value: client.put("/admin/salon", headers=two[who], json={"calendar_id": value})
    assert put("first_staff", "studio@group.calendar.google.com").status_code == 200
    assert put("other_staff", "STUDIO@group.calendar.google.com").status_code == 409
    assert put("other_staff", "primary").status_code == 422
    assert put("first_staff", "").json()["calendar_id"] is None


def test_each_salons_email_carries_its_own_name_and_reply_address(client, headers, two):
    client.put(f"/platform/salons/{two['first']}", headers=two["platform"], json={
        "name": "The Style Studio", "sender_name": 'Studio "Front" <Desk>', "reply_to": "desk@example.com"})
    assert _book(client, headers, two["first"]).status_code == 201
    claimed = client.post("/internal/notifications/claim", headers=headers, json={"batch_size": 20}).json()
    [mail] = [n for n in claimed["notifications"] if n["kind"] == "CONFIRMATION"]
    assert (mail["from_name"], mail["reply_to"]) == ("Studio Front Desk", "desk@example.com")


def test_one_salons_booking_limit_does_not_affect_another(client, headers, two):
    client.put(f"/platform/salons/{two['other']}", headers=two["platform"],
               json={"name": OTHER, "booking_limit_per_minute": 1})
    cancel = lambda salon: client.post("/appointments/00000000-0000-0000-0000-000000000000/cancel",
                                       headers={**headers, "X-Salon-ID": salon}, json={}).status_code
    assert [cancel(two["other"]), cancel(two["other"]), cancel(two["first"])] == [404, 429, 404]
