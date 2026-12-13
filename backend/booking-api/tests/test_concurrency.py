"""PostgreSQL integration tests for concurrent booking guarantees.

Run only against a dedicated disposable database configured by TEST_DATABASE_URL.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import Appointment, Service, Stylist
from app.schemas import AppointmentCreate
from app.services import DomainError, create_appointment

TZ = ZoneInfo("Asia/Kolkata")


def _catalog():
    with SessionLocal() as db:
        service = db.scalar(select(Service).where(Service.name == "Classic Haircut"))
        stylist = db.scalar(select(Stylist).where(Stylist.email == "priya@style-studio.example"))
        assert service is not None, "Seed service Classic Haircut is required"
        assert stylist is not None, "Seed stylist Priya Sharma is required"
        return service.id, stylist.id


def _weekday_slot(days_ahead: int = 10):
    value = datetime.now(TZ).date() + timedelta(days=days_ahead)
    while value.isoweekday() > 6:
        value += timedelta(days=1)
    return datetime(value.year, value.month, value.day, 11, 0, tzinfo=TZ)


def _payload(service_id, stylist_id, start_at, *, key, phone):
    return AppointmentCreate(
        customer_name="Concurrency Test Customer",
        customer_phone=phone,
        service_ids=[service_id],
        stylist_id=stylist_id,
        start_at=start_at,
        idempotency_key=key,
    )


def _run_concurrently(payloads):
    barrier = Barrier(len(payloads))

    def worker(payload):
        with SessionLocal() as db:
            barrier.wait(timeout=15)
            try:
                appointment = create_appointment(db, payload)
                return ("ok", str(appointment.id))
            except DomainError as exc:
                return ("domain_error", exc.status_code)

    with ThreadPoolExecutor(max_workers=len(payloads)) as pool:
        return list(pool.map(worker, payloads))


def test_concurrent_different_keys_for_same_slot_create_exactly_one_booking():
    service_id, stylist_id = _catalog()
    start_at = _weekday_slot()
    marker = uuid4().hex[:10]
    payloads = [
        _payload(service_id, stylist_id, start_at,
                 key=f"slot-race-{marker}-{index}",
                 phone=f"9198{index:08d}")
        for index in range(2)
    ]

    outcomes = _run_concurrently(payloads)
    assert sum(result[0] == "ok" for result in outcomes) == 1, outcomes
    assert sum(result == ("domain_error", 409) for result in outcomes) == 1, outcomes

    with SessionLocal() as db:
        count = db.scalar(select(func.count()).select_from(Appointment).where(
            Appointment.stylist_id == stylist_id,
            Appointment.start_at == start_at.astimezone(ZoneInfo("UTC")),
            Appointment.status.in_(["PENDING", "CONFIRMED"]),
        ))
    assert count == 1


def test_concurrent_same_idempotency_key_returns_same_appointment():
    service_id, stylist_id = _catalog()
    payload = _payload(
        service_id, stylist_id, _weekday_slot(11),
        key=f"same-key-{uuid4().hex}", phone=f"9197{uuid4().int % 10**8:08d}",
    )
    outcomes = _run_concurrently([payload for _ in range(8)])

    assert all(result[0] == "ok" for result in outcomes), outcomes
    assert len({result[1] for result in outcomes}) == 1, outcomes

    with SessionLocal() as db:
        count = db.scalar(select(func.count()).select_from(Appointment).where(
            Appointment.idempotency_key == payload.idempotency_key
        ))
    assert count == 1
