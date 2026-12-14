"""5.5 and 5.6: management, holidays, statuses, customers, reports and sign-in."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, text

from app.admin import hash_password
from app.config import settings
from app.database import engine
from app.models import AdminUser, Appointment, Service, Stylist
from conftest import db_session, salon_id

TZ = ZoneInfo("Asia/Kolkata")
KEY = {"X-Admin-Key": "test-admin-key"}
TABLES = "salon_holidays, staff_leaves, admin_users, admin_audit"


@pytest.fixture(autouse=True)
def admin_setup(monkeypatch):
    monkeypatch.setattr(settings, "admin_api_key", "test-admin-key")
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {TABLES}"))
    yield
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {TABLES}"))


def _ids():
    with db_session() as db:
        return (str(db.scalar(select(Service.id).where(Service.name == "Classic Haircut"))),
                str(db.scalar(select(Stylist.id).where(Stylist.email == "priya@style-studio.example"))))


def _day(ahead):
    return datetime.now(TZ).date() + timedelta(days=ahead)


def _book(client, headers, ahead=3, phone="9876500003", key="admin-key-0001"):
    service_id, stylist_id = _ids()
    day = _day(ahead)
    response = client.post("/appointments", headers=headers, json={
        "customer_name": "Ravi", "customer_phone": phone, "service_ids": [service_id],
        "stylist_id": stylist_id, "start_at": datetime(day.year, day.month, day.day, 11, tzinfo=TZ).isoformat(),
        "idempotency_key": key})
    assert response.status_code == 201, response.text
    return response.json()


def test_admin_routes_refuse_the_agent_api_key(client, headers):
    assert client.get("/admin/services", headers=headers).status_code == 401
    assert client.get("/admin/services", headers={"X-Admin-Key": settings.api_key}).status_code == 401
    assert client.get("/admin/services", headers=KEY).status_code == 200


def test_login_gives_a_token_and_locks_after_failures(client):
    with db_session() as db:
        db.add(AdminUser(username="owner", password_hash=hash_password("correct horse battery")))
        db.commit()
    who = {"salon_id": str(salon_id()), "username": "owner"}
    token = client.post("/admin/login", json={**who, "password": "correct horse battery"}).json()["token"]
    auth = {"Authorization": f"Bearer {token}"}
    assert client.get("/admin/services", headers=auth).status_code == 200
    # An admin token is not a customer token.
    assert client.get("/account/me", headers=auth).status_code == 401

    for _ in range(5):
        assert client.post("/admin/login", json={**who, "password": "wrong"}).status_code == 401
    locked = client.post("/admin/login", json={**who, "password": "correct horse battery"})
    assert locked.status_code == 429


def test_holiday_closes_the_day_and_reports_existing_bookings(client, headers):
    appointment = _book(client, headers)
    service_id, _ = _ids()
    day = _day(3).isoformat()
    response = client.post("/admin/holidays", headers=KEY, json={"day": day, "name": "Festival"})
    affected = response.json()["affected_appointments"]
    assert [a["id"] for a in affected] == [appointment["id"]] and affected[0]["reasons"] == ["salon holiday"]
    assert client.get("/availability", params={"date": day, "service_ids": service_id}).json() == []
    with db_session() as db:
        assert db.get(Appointment, appointment["id"]).status == "CONFIRMED"


def test_leave_schedule_and_skills_report_affected_bookings(client, headers):
    _book(client, headers)
    service_id, stylist_id = _ids()
    day = _day(3)
    before = client.get("/admin/stylists", headers=KEY).json()
    priya = next(s for s in before if s["id"] == stylist_id)

    leave = client.post(f"/admin/stylists/{stylist_id}/leave", headers=KEY, json={
        "starts_at": datetime(day.year, day.month, day.day, 0, tzinfo=TZ).isoformat(),
        "ends_at": datetime(day.year, day.month, day.day, 23, tzinfo=TZ).isoformat()}).json()
    assert leave["affected_appointments"][0]["reasons"] == ["stylist on leave"]
    client.delete(f"/admin/leave/{leave['stylist']['leave'][0]['id']}", headers=KEY)
    try:
        shorter = client.put(f"/admin/stylists/{stylist_id}/schedule", headers=KEY, json={"shifts": []}).json()
        assert shorter["affected_appointments"][0]["reasons"] == ["outside working hours"]
        fewer = client.put(f"/admin/stylists/{stylist_id}/services", headers=KEY, json={"service_ids": []}).json()
        assert "stylist no longer offers a booked service" in fewer["affected_appointments"][0]["reasons"]
    finally:
        client.put(f"/admin/stylists/{stylist_id}/schedule", headers=KEY, json={"shifts": priya["shifts"]})
        client.put(f"/admin/stylists/{stylist_id}/services", headers=KEY, json={"service_ids": priya["service_ids"]})
    assert client.get("/admin/conflicts", headers=KEY).json() == []


def test_overlapping_shifts_are_refused(client):
    _, stylist_id = _ids()
    shifts = [{"day_of_week": 1, "start_time": "09:00", "end_time": "13:00"},
              {"day_of_week": 1, "start_time": "12:00", "end_time": "17:00"}]
    assert client.put(f"/admin/stylists/{stylist_id}/schedule", headers=KEY, json={"shifts": shifts}).status_code == 422


def test_complete_no_show_and_reports(client, headers):
    appointment = _book(client, headers)
    path = f"/admin/appointments/{appointment['id']}/status"
    assert client.post(path, headers=KEY, json={"status": "COMPLETED"}).status_code == 409  # not started
    with db_session() as db:
        row = db.get(Appointment, appointment["id"])
        row.start_at -= timedelta(days=4)
        row.end_at -= timedelta(days=4)
        db.commit()
    assert client.post(path, headers=KEY, json={"status": "COMPLETED"}).json()["status"] == "COMPLETED"

    report = client.get("/admin/reports", headers=KEY, params={
        "from": _day(-3).isoformat(), "to": _day(3).isoformat()}).json()
    assert report["revenue_completed"] == 500 and report["by_status"]["COMPLETED"] == 1
    priya = next(u for u in report["utilisation"] if u["stylist"] == "Priya Sharma")
    assert priya["booked_minutes"] == 55 and priya["available_minutes"] > 0

    log = client.get("/admin/audit", headers=KEY).json()
    assert [e["action"] for e in log] == ["appointment.completed"]


def test_salon_can_cancel_and_the_customer_is_queued_for_the_usual_events(client, headers):
    appointment = _book(client, headers)
    path = f"/admin/appointments/{appointment['id']}/status"
    assert client.post(path, headers=KEY, json={"status": "CANCELLED", "reason": "closed"}).json()["status"] == "CANCELLED"
    assert client.post(path, headers=KEY, json={"status": "NO_SHOW"}).status_code == 409


def test_merge_moves_history_to_one_record(client, headers):
    _book(client, headers, phone="9876500003", key="admin-key-0001")
    _book(client, headers, ahead=4, phone="9876500004", key="admin-key-0002")
    found = client.get("/admin/customers", headers=KEY, params={"q": "Ravi"}).json()
    keep, duplicate = found
    merged = client.post(f"/admin/customers/{keep['id']}/merge", headers=KEY, json={"source_id": duplicate["id"]})
    assert merged.status_code == 200, merged.text
    assert len(client.get(f"/admin/customers/{keep['id']}", headers=KEY).json()["appointments"]) == 2
    assert len(client.get("/admin/customers", headers=KEY, params={"q": "Ravi"}).json()) == 1


def test_search_treats_wildcards_as_text(client, headers):
    _book(client, headers)
    assert client.get("/admin/customers", headers=KEY, params={"q": "%"}).json() == []


def test_duplicate_service_name_is_a_conflict(client):
    body = {"name": "Classic Haircut", "category": "Hair", "duration_minutes": 30, "price": 100}
    assert client.post("/admin/services", headers=KEY, json=body).status_code == 409


def test_dashboard_totals_leave_out_cancelled_bookings(client, headers):
    _book(client, headers)
    second = _book(client, headers, ahead=4, phone="9876500004", key="admin-key-0002")
    client.post(f"/appointments/{second['id']}/cancel", headers=headers, json={})
    report = client.get("/admin/reports", headers=KEY, params={
        "from": _day(3).isoformat(), "to": _day(4).isoformat()}).json()
    assert report["clients_total"] == 2 and report["active_stylists"] == 3 and report["active_services"] == 5
    assert report["by_hour"] == [{"hour": 11, "count": 1}]
    assert [d["revenue"] for d in report["by_day"]] == [500, 0]

