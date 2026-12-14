from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select, and_, text
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert as pg_insert

from .config import settings
from .phone import same_phone
from .notifications import queue_notifications
from .salons import current_salon
from .models import (
    Service, Stylist, StaffService, StaffSchedule, StaffLeave,
    Appointment, AppointmentService, Customer, OutboxEvent, SalonHoliday
)

ACTIVE_STATUSES = ("PENDING", "CONFIRMED")


class DomainError(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail


def get_timezone(db: Session) -> ZoneInfo:
    return ZoneInfo(current_salon(db).timezone)


def is_holiday(db: Session, day: date) -> bool:
    return db.scalar(select(SalonHoliday.day).where(SalonHoliday.day == day)) is not None


def get_selected_services(db: Session, service_ids: list[UUID]) -> list[Service]:
    # Reject duplicate IDs rather than silently double-counting a service.
    if len(set(service_ids)) != len(service_ids):
        raise DomainError(422, "Duplicate service IDs are not allowed")
    rows = list(db.scalars(
        select(Service).where(Service.id.in_(service_ids), Service.is_active.is_(True))
    ))
    if len(rows) != len(service_ids):
        raise DomainError(422, "One or more services are invalid or inactive")
    # Preserve the order requested by the customer.
    by_id = {row.id: row for row in rows}
    return [by_id[sid] for sid in service_ids]


def service_totals(services: list[Service]) -> tuple[int, Decimal, int]:
    # Each service's configured buffer is included after that service.
    duration = sum(s.duration_minutes + s.buffer_minutes for s in services)
    customer_duration = sum(s.duration_minutes for s in services)
    price = sum((Decimal(s.price) for s in services), Decimal("0.00"))
    return duration, price, customer_duration


def stylist_can_perform(db: Session, stylist_id: UUID, services: list[Service]) -> bool:
    supported = set(db.scalars(
        select(StaffService.service_id).where(StaffService.stylist_id == stylist_id)
    ))
    return all(service.id in supported for service in services)


def is_within_schedule(db: Session, stylist_id: UUID, start_at: datetime, end_at: datetime) -> bool:
    tz = get_timezone(db)
    local_start = start_at.astimezone(tz)
    local_end = end_at.astimezone(tz)
    # POC supports appointments within one local calendar day.
    if local_start.date() != local_end.date():
        return False
    if is_holiday(db, local_start.date()):
        return False
    weekday = local_start.isoweekday()
    schedules = list(db.scalars(select(StaffSchedule).where(
        StaffSchedule.stylist_id == stylist_id,
        StaffSchedule.day_of_week == weekday,
        StaffSchedule.is_working.is_(True)
    )))
    return any(
        local_start.time().replace(tzinfo=None) >= s.start_time
        and local_end.time().replace(tzinfo=None) <= s.end_time
        for s in schedules
    )


def has_conflict(db: Session, stylist_id: UUID, start_at: datetime, end_at: datetime,
                 exclude_appointment_id: UUID | None = None) -> bool:
    query = select(Appointment.id).where(
        Appointment.stylist_id == stylist_id,
        Appointment.status.in_(ACTIVE_STATUSES),
        Appointment.start_at < end_at,
        Appointment.end_at > start_at,
    )
    if exclude_appointment_id:
        query = query.where(Appointment.id != exclude_appointment_id)
    if db.scalar(query.limit(1)):
        return True

    leave = db.scalar(select(StaffLeave.id).where(
        StaffLeave.stylist_id == stylist_id,
        StaffLeave.starts_at < end_at,
        StaffLeave.ends_at > start_at
    ).limit(1))
    return leave is not None


def earliest_bookable() -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=settings.booking_min_notice_minutes)


def latest_bookable_date(db: Session) -> date:
    today = datetime.now(get_timezone(db)).date()
    return today + timedelta(days=settings.booking_max_days_ahead)


def check_booking_window(db: Session, start_at: datetime) -> None:
    if start_at <= earliest_bookable():
        raise DomainError(409, "Requested time is in the past or too soon to book")
    if start_at.astimezone(get_timezone(db)).date() > latest_bookable_date(db):
        raise DomainError(409, f"Bookings open at most {settings.booking_max_days_ahead} days ahead")


def check_changeable(appointment: Appointment) -> None:
    if appointment.status not in ACTIVE_STATUSES:
        raise DomainError(409, "Only active appointments can be changed")
    cutoff = datetime.now(timezone.utc) + timedelta(minutes=settings.change_cutoff_minutes)
    if appointment.start_at <= cutoff:
        raise DomainError(409, "This appointment has started or is too close to change. Please contact the salon.")


def find_customer_appointment(db: Session, booking_reference: str, phone: str) -> Appointment:
    appointment = db.scalar(select(Appointment).where(
        Appointment.booking_reference == booking_reference.strip().upper()
    ))
    customer = db.get(Customer, appointment.customer_id) if appointment else None
    # One message for both cases, so references cannot be probed.
    if not customer or not same_phone(customer.phone, phone):
        raise DomainError(404, "No appointment matches that reference and phone number")
    return appointment


def describe_appointment(db: Session, appointment: Appointment) -> dict:
    tz = get_timezone(db)
    rows = list(db.scalars(select(AppointmentService).where(
        AppointmentService.appointment_id == appointment.id
    ).order_by(AppointmentService.service_name)))
    stylist = db.get(Stylist, appointment.stylist_id)
    try:
        check_changeable(appointment)
        can_change = True
    except DomainError:
        can_change = False
    return {
        "booking_reference": appointment.booking_reference,
        "status": appointment.status,
        "services": [row.service_name for row in rows],
        "service_ids": [str(row.service_id) for row in rows],
        "stylist_name": stylist.name if stylist else None,
        "stylist_id": str(appointment.stylist_id),
        "start_at": appointment.start_at.astimezone(tz).isoformat(),
        "end_at": appointment.end_at.astimezone(tz).isoformat(),
        "total_amount": str(appointment.total_amount),
        "can_change": can_change,
    }


def find_next_availability(db: Session, from_date: date, service_ids: list[UUID],
                           stylist_id: UUID | None = None, days: int = 14,
                           slots_per_day: int = 6) -> list[dict]:
    """The first few days with free slots, for when the wanted day is full."""
    found = []
    first = max(from_date, datetime.now(get_timezone(db)).date())
    for offset in range(days):
        day = first + timedelta(days=offset)
        slots = find_availability(db, day, service_ids, stylist_id)
        if slots:
            found.append({"date": day, "slots": slots[:slots_per_day]})
        if len(found) == 3:
            break
    return found


def calculate_end(start_at: datetime, services: list[Service]) -> datetime:
    total_minutes, _, _ = service_totals(services)
    return start_at + timedelta(minutes=total_minutes)


def find_availability(db: Session, requested_date: date, service_ids: list[UUID],
                      stylist_id: UUID | None = None) -> list[dict]:
    services = get_selected_services(db, service_ids)
    total_minutes, price, customer_minutes = service_totals(services)
    tz = get_timezone(db)
    interval = current_salon(db).slot_interval_minutes

    stylist_query = select(Stylist).where(Stylist.is_active.is_(True))
    if stylist_id:
        stylist_query = stylist_query.where(Stylist.id == stylist_id)
    stylists = list(db.scalars(stylist_query.order_by(Stylist.name)))

    results = []
    if requested_date > latest_bookable_date(db) or is_holiday(db, requested_date):
        return results
    earliest = earliest_bookable()
    for stylist in stylists:
        if not stylist_can_perform(db, stylist.id, services):
            continue
        schedules = list(db.scalars(select(StaffSchedule).where(
            StaffSchedule.stylist_id == stylist.id,
            StaffSchedule.day_of_week == requested_date.isoweekday(),
            StaffSchedule.is_working.is_(True)
        )))
        for schedule in schedules:
            current = datetime.combine(requested_date, schedule.start_time, tzinfo=tz)
            closing = datetime.combine(requested_date, schedule.end_time, tzinfo=tz)
            while current + timedelta(minutes=total_minutes) <= closing:
                end_at = current + timedelta(minutes=total_minutes)
                if current > earliest and not has_conflict(db, stylist.id, current, end_at):
                    results.append({
                        "stylist_id": stylist.id,
                        "stylist_name": stylist.name,
                        "start_at": current,
                        "end_at": end_at,
                        "duration_minutes": customer_minutes,
                        "total_amount": price,
                    })
                current += timedelta(minutes=interval)

    return sorted(results, key=lambda x: (x["start_at"], x["stylist_name"]))


def _appointment_event_payload(db: Session, appointment: Appointment, customer: Customer, event_type: str) -> dict:
    stylist = db.get(Stylist, appointment.stylist_id)
    service_rows = list(db.scalars(select(AppointmentService).where(
        AppointmentService.appointment_id == appointment.id
    )))
    return {
        "appointment_id": str(appointment.id),
        "booking_reference": appointment.booking_reference,
        "stylist_id": str(appointment.stylist_id),
        "stylist_name": stylist.name if stylist else None,
        "calendar_id": current_salon(db).calendar_id,
        "calendar_event_id": appointment.calendar_event_id,
        "customer_name": customer.name,
        "customer_email": customer.email,
        "customer_phone": customer.phone,
        "service_names": [row.service_name for row in service_rows],
        "start_at": appointment.start_at.isoformat(),
        "end_at": appointment.end_at.isoformat(),
        "status": appointment.status,
        "event_type": event_type,
    }


def _same_idempotent_booking(db: Session, existing: Appointment, payload) -> bool:
    existing_service_ids = set(db.scalars(
        select(AppointmentService.service_id).where(
            AppointmentService.appointment_id == existing.id
        )
    ))
    requested_service_ids = set(payload.service_ids)
    existing_customer = db.get(Customer, existing.customer_id)
    return bool(
        existing.stylist_id == payload.stylist_id
        and existing.start_at == payload.start_at.astimezone(timezone.utc)
        and existing_service_ids == requested_service_ids
        and existing_customer
        and same_phone(existing_customer.phone, payload.customer_phone)
        and existing_customer.name == payload.customer_name
        and (
            payload.customer_email is None
            or existing_customer.email == payload.customer_email
        )
    )


def create_appointment(db: Session, payload) -> Appointment:
    # Fast path for a replay after a completed request.
    existing = db.scalar(select(Appointment).where(
        Appointment.idempotency_key == payload.idempotency_key
    ))
    if existing:
        if not _same_idempotent_booking(db, existing, payload):
            raise DomainError(409, "Idempotency key was already used for a different booking request")
        return existing

    try:
        services = get_selected_services(db, payload.service_ids)
        stylist = db.get(Stylist, payload.stylist_id)
        if not stylist or not stylist.is_active:
            raise DomainError(404, "Stylist not found or inactive")
        if not stylist_can_perform(db, stylist.id, services):
            raise DomainError(422, "Selected stylist does not provide every selected service")

        start_at = payload.start_at.astimezone(timezone.utc)
        end_at = calculate_end(start_at, services)
        check_booking_window(db, start_at)
        if not is_within_schedule(db, stylist.id, start_at, end_at):
            raise DomainError(409, "Requested time is outside the stylist's working hours")
        if has_conflict(db, stylist.id, start_at, end_at):
            # Another identical request may have committed after the initial
            # idempotency lookup but before this availability check.
            replay = db.scalar(select(Appointment).where(
                Appointment.idempotency_key == payload.idempotency_key
            ))
            if replay:
                if _same_idempotent_booking(db, replay, payload):
                    return replay
                raise DomainError(
                    409, "Idempotency key was already used for a different booking request"
                )
            raise DomainError(409, "Requested slot is no longer available")

        # Atomically create/update the customer. A SELECT-then-INSERT sequence
        # is unsafe under concurrency because Customer.phone is UNIQUE: several
        # identical requests can all observe no customer and race to insert it.
        customer_insert = pg_insert(Customer).values(
            name=payload.customer_name,
            phone=payload.customer_phone,
            email=payload.customer_email,
        ).on_conflict_do_update(
            index_elements=[Customer.salon_id, Customer.phone],
            set_={
                "name": payload.customer_name,
                # Preserve an existing email when the request omits one,
                # matching the previous service behaviour.
                "email": (
                    payload.customer_email
                    if payload.customer_email is not None
                    else Customer.email
                ),
            },
        ).returning(Customer.id)

        customer_id = db.scalar(customer_insert)
        customer = db.get(Customer, customer_id)
        if customer is None:
            raise RuntimeError("Customer upsert completed but customer could not be loaded")

        _, total_price, _ = service_totals(services)
        appointment = Appointment(
            customer_id=customer.id,
            stylist_id=stylist.id,
            start_at=start_at,
            end_at=end_at,
            status="CONFIRMED",
            total_amount=total_price,
            idempotency_key=payload.idempotency_key,
            contact_email=payload.customer_email,
        )
        db.add(appointment)
        db.flush()

        for service in services:
            db.add(AppointmentService(
                appointment_id=appointment.id,
                service_id=service.id,
                service_name=service.name,
                duration_minutes=service.duration_minutes,
                buffer_minutes=service.buffer_minutes,
                price=service.price
            ))

        db.add(OutboxEvent(
            aggregate_id=appointment.id,
            event_type="APPOINTMENT_CONFIRMED",
            payload=_appointment_event_payload(db, appointment, customer, "APPOINTMENT_CONFIRMED")
        ))
        queue_notifications(db, appointment, customer, "CONFIRMATION")
        db.commit()
        db.refresh(appointment)
        return appointment

    except IntegrityError as exc:
        db.rollback()
        # A concurrent request may have won the idempotency-key race.
        if payload.idempotency_key:
            replay = db.scalar(select(Appointment).where(
                Appointment.idempotency_key == payload.idempotency_key
            ))
            if replay:
                if _same_idempotent_booking(db, replay, payload):
                    return replay
                raise DomainError(
                    409, "Idempotency key was already used for a different booking request"
                ) from exc

        # PostgreSQL exclusion_violation (23P01) protects against two requests
        # passing the availability check at the same time.
        sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
        if sqlstate == "23P01":
            raise DomainError(409, "That slot was just booked. Please choose another time.") from exc
        raise DomainError(409, "Booking could not be saved because of a concurrent data change. Please retry.") from exc
    except Exception:
        db.rollback()
        raise


def reschedule_appointment(db: Session, appointment_id: UUID, new_start_at: datetime,
                           commit: bool = True) -> Appointment:
    appointment = db.scalar(
        select(Appointment).where(Appointment.id == appointment_id).with_for_update()
    )
    if not appointment:
        raise DomainError(404, "Appointment not found")
    check_changeable(appointment)

    service_rows = list(db.scalars(select(AppointmentService).where(
        AppointmentService.appointment_id == appointment.id
    )))
    # Use snapshotted durations and buffers for historical consistency.
    total_minutes = sum(x.duration_minutes + x.buffer_minutes for x in service_rows)
    start_at = new_start_at.astimezone(timezone.utc)
    end_at = start_at + timedelta(minutes=total_minutes)
    check_booking_window(db, start_at)
    if not is_within_schedule(db, appointment.stylist_id, start_at, end_at):
        raise DomainError(409, "Requested time is outside the stylist's working hours")
    if has_conflict(db, appointment.stylist_id, start_at, end_at, appointment.id):
        raise DomainError(409, "Requested slot is unavailable")

    appointment.start_at = start_at
    appointment.end_at = end_at
    appointment.updated_at = datetime.now(timezone.utc)
    customer = db.get(Customer, appointment.customer_id)
    db.add(OutboxEvent(
        aggregate_id=appointment.id,
        event_type="APPOINTMENT_RESCHEDULED",
        payload=_appointment_event_payload(db, appointment, customer, "APPOINTMENT_RESCHEDULED")
    ))
    queue_notifications(db, appointment, customer, "RESCHEDULE")
    try:
        # Flush first so a slot conflict surfaces here even when the caller commits.
        db.flush()
        if commit:
            db.commit()
        db.refresh(appointment)
        return appointment
    except IntegrityError as exc:
        db.rollback()
        raise DomainError(409, "That slot was just booked. Please choose another time.") from exc


def cancel_appointment(db: Session, appointment_id: UUID, reason: str | None,
                       commit: bool = True, by_salon: bool = False) -> Appointment:
    appointment = db.scalar(
        select(Appointment).where(Appointment.id == appointment_id).with_for_update()
    )
    if not appointment:
        raise DomainError(404, "Appointment not found")
    if appointment.status == "CANCELLED":
        return appointment
    # The salon may cancel inside the customer's notice period.
    if not by_salon:
        check_changeable(appointment)
    elif appointment.status not in ACTIVE_STATUSES:
        raise DomainError(409, "Only active appointments can be cancelled")
    appointment.status = "CANCELLED"
    appointment.cancellation_reason = reason
    appointment.updated_at = datetime.now(timezone.utc)
    customer = db.get(Customer, appointment.customer_id)
    payload = _appointment_event_payload(db, appointment, customer, "APPOINTMENT_CANCELLED")
    payload["cancellation_reason"] = reason
    db.add(OutboxEvent(
        aggregate_id=appointment.id,
        event_type="APPOINTMENT_CANCELLED",
        payload=payload
    ))
    queue_notifications(db, appointment, customer, "CANCELLATION")
    db.flush()
    if commit:
        db.commit()
    db.refresh(appointment)
    return appointment
