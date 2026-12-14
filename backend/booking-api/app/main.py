import logging
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select, or_
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db, get_system_db
from .salons import booking_limit, salon_db
from .models import Service, Stylist, Appointment, OutboxEvent
from .schemas import (
    ServiceOut, StylistOut, SlotOut, AppointmentCreate,
    AppointmentOut, RescheduleRequest, CancelRequest, PendingRescheduleRequest, PendingCancellationRequest, OutboxClaimRequest, AppointmentLookup,
    OutboxCompleteRequest, OutboxRetryRequest, PendingBookingRequest, PendingActionConfirmation
)
from .security import require_api_key
from .account import router as account_router
from .admin import router as admin_router
from .platform import router as platform_router
from .platform import public_router as salon_router
from .calendar_sync import calendar_instruction
from .notifications import claim_notifications, start_sending, mark_sent, mark_failed
from .observability import RequestProtectionMiddleware, configure_json_logging
from .pending_actions import (prepare_booking_action, confirm_booking_action, reject_booking_action,
    prepare_reschedule_action, prepare_cancellation_action, confirm_appointment_action)
from .services import (
    DomainError, find_availability, create_appointment,
    reschedule_appointment, cancel_appointment,
    find_next_availability, find_customer_appointment, describe_appointment
)

configure_json_logging(settings.log_level)
logger = logging.getLogger("salon.booking")

app = FastAPI(
    title="Salon Booking API",
    version="0.1.0",
    description="Sprint 1 booking foundation for the Salon Appointment POC",
    docs_url="/docs" if settings.app_env != "production" else None,
    redoc_url="/redoc" if settings.app_env != "production" else None,
)

app.add_middleware(
    RequestProtectionMiddleware,
    default_limit=settings.rate_limit_per_minute,
    mutation_limit=settings.mutation_rate_limit_per_minute,
    max_body_bytes=settings.max_request_body_bytes,
    redis_url=settings.redis_url,
    service_key=settings.api_key,
    salon_limit=booking_limit,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-API-Key", "X-Salon-ID", "Idempotency-Key", "X-Correlation-ID"],
    expose_headers=["X-Correlation-ID", "Retry-After"],
)


app.include_router(account_router)
app.include_router(admin_router)
app.include_router(platform_router)
app.include_router(salon_router)


@app.exception_handler(DomainError)
async def domain_error_handler(request, exc: DomainError):
    raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@app.get("/health/live", tags=["health"])
def live():
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def ready(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"status": "ready", "database": "connected"}


@app.get("/services", response_model=list[ServiceOut], tags=["catalog"])
def list_services(db: Session = Depends(salon_db)):
    return list(db.scalars(
        select(Service).where(Service.is_active.is_(True)).order_by(Service.category, Service.name)
    ))


@app.get("/stylists", response_model=list[StylistOut], tags=["catalog"])
def list_stylists(
    service_id: UUID | None = None,
    db: Session = Depends(salon_db),
):
    query = select(Stylist).where(Stylist.is_active.is_(True))
    if service_id:
        from .models import StaffService
        query = query.join(StaffService).where(StaffService.service_id == service_id)
    return list(db.scalars(query.order_by(Stylist.name)).unique())


@app.get("/availability", response_model=list[SlotOut], tags=["booking"])
def availability(
    date_value: date = Query(alias="date"),
    service_ids: list[UUID] = Query(min_length=1),
    stylist_id: UUID | None = None,
    db: Session = Depends(salon_db),
):
    try:
        return find_availability(db, date_value, service_ids, stylist_id)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@app.get("/availability/next", tags=["booking"])
def next_availability(
    from_date: date,
    service_ids: list[UUID] = Query(min_length=1, max_length=8),
    stylist_id: UUID | None = None,
    db: Session = Depends(salon_db),
):
    try:
        return find_next_availability(db, from_date, service_ids, stylist_id)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)


# POST keeps the phone number out of URLs and access logs.
@app.post("/appointments/lookup", tags=["booking"], dependencies=[Depends(require_api_key)])
def lookup_appointment(payload: AppointmentLookup, db: Session = Depends(salon_db)):
    try:
        appointment = find_customer_appointment(db, payload.booking_reference, payload.customer_phone)
        return describe_appointment(db, appointment)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@app.post(
    "/appointments",
    response_model=AppointmentOut,
    status_code=201,
    tags=["booking"],
    dependencies=[Depends(require_api_key)],
)
def book(payload: AppointmentCreate, db: Session = Depends(salon_db)):
    try:
        return create_appointment(db, payload)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@app.get(
    "/appointments/{appointment_id}",
    response_model=AppointmentOut,
    tags=["booking"],
    dependencies=[Depends(require_api_key)],
)
def get_appointment(appointment_id: UUID, db: Session = Depends(salon_db)):
    appointment = db.get(Appointment, appointment_id)
    if not appointment:
        raise HTTPException(status_code=404, detail="Appointment not found")
    return appointment


@app.patch(
    "/appointments/{appointment_id}/reschedule",
    response_model=AppointmentOut,
    tags=["booking"],
    dependencies=[Depends(require_api_key)],
)
def reschedule(appointment_id: UUID, payload: RescheduleRequest, db: Session = Depends(salon_db)):
    try:
        return reschedule_appointment(db, appointment_id, payload.new_start_at)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@app.post(
    "/appointments/{appointment_id}/cancel",
    response_model=AppointmentOut,
    tags=["booking"],
    dependencies=[Depends(require_api_key)],
)
def cancel(appointment_id: UUID, payload: CancelRequest, db: Session = Depends(salon_db)):
    try:
        return cancel_appointment(db, appointment_id, payload.reason)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@app.post("/internal/notifications/claim", tags=["internal integrations"],
          dependencies=[Depends(require_api_key)])
def claim_due_notifications(payload: OutboxClaimRequest, db: Session = Depends(get_system_db)):
    return {"notifications": claim_notifications(db, payload.batch_size, payload.lease_seconds)}


@app.post("/internal/notifications/{notification_id}/sending", tags=["internal integrations"],
          dependencies=[Depends(require_api_key)])
def notification_sending(notification_id: UUID, db: Session = Depends(get_system_db)):
    result = start_sending(db, notification_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"send": result}


@app.post("/internal/notifications/{notification_id}/sent", tags=["internal integrations"],
          dependencies=[Depends(require_api_key)])
def notification_sent(notification_id: UUID, db: Session = Depends(get_system_db)):
    result = mark_sent(db, notification_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"status": result}


@app.post("/internal/notifications/{notification_id}/failed", tags=["internal integrations"],
          dependencies=[Depends(require_api_key)])
def notification_failed(notification_id: UUID, payload: OutboxRetryRequest, db: Session = Depends(get_system_db)):
    result = mark_failed(db, notification_id, payload.error)
    if result is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"status": result}


# Internal integration endpoints. n8n calls these using the same X-API-Key header.
@app.post(
    "/internal/outbox/claim",
    tags=["internal integrations"],
    dependencies=[Depends(require_api_key)],
)
def claim_outbox_events(payload: OutboxClaimRequest, db: Session = Depends(get_system_db)):
    now = datetime.now(timezone.utc)
    eligible = select(OutboxEvent).where(
        or_(
            (OutboxEvent.status.in_(["PENDING", "FAILED"]) & (OutboxEvent.next_attempt_at <= now)),
            (OutboxEvent.status == "PROCESSING") & (OutboxEvent.locked_until < now),
        )
    ).order_by(OutboxEvent.created_at).limit(payload.batch_size).with_for_update(skip_locked=True)
    events = list(db.scalars(eligible))
    for event in events:
        event.status = "PROCESSING"
        event.attempts += 1
        event.locked_until = now + timedelta(seconds=payload.lease_seconds)
        event.last_error = None
    db.commit()
    return {"events": [
        {"id": str(event.id), "aggregate_id": str(event.aggregate_id),
         "event_type": event.event_type, "payload": event.payload,
         "calendar": calendar_instruction(db, event.aggregate_id),
         "attempts": event.attempts}
        for event in events
    ]}


@app.post(
    "/internal/outbox/{event_id}/complete",
    tags=["internal integrations"],
    dependencies=[Depends(require_api_key)],
)
def complete_outbox_event(
    event_id: UUID, payload: OutboxCompleteRequest, db: Session = Depends(get_system_db)
):
    event = db.scalar(select(OutboxEvent).where(OutboxEvent.id == event_id).with_for_update())
    if not event:
        raise HTTPException(status_code=404, detail="Outbox event not found")
    if event.status == "PROCESSED":
        return {"status": "PROCESSED", "event_id": str(event.id)}
    if event.status != "PROCESSING":
        raise HTTPException(status_code=409, detail="Outbox event is not currently leased")
    if payload.calendar_event_id and event.event_type in ("APPOINTMENT_CONFIRMED", "APPOINTMENT_RESCHEDULED"):
        appointment = db.get(Appointment, event.aggregate_id)
        if appointment:
            appointment.calendar_event_id = payload.calendar_event_id
    event.status = "PROCESSED"
    event.processed_at = datetime.now(timezone.utc)
    event.locked_until = None
    event.last_error = None
    db.commit()
    return {"status": "PROCESSED", "event_id": str(event.id)}


@app.post(
    "/internal/outbox/{event_id}/retry",
    tags=["internal integrations"],
    dependencies=[Depends(require_api_key)],
)
def retry_outbox_event(
    event_id: UUID, payload: OutboxRetryRequest, db: Session = Depends(get_system_db)
):
    event = db.scalar(select(OutboxEvent).where(OutboxEvent.id == event_id).with_for_update())
    if not event:
        raise HTTPException(status_code=404, detail="Outbox event not found")
    if event.status == "PROCESSED":
        return {"status": "PROCESSED", "event_id": str(event.id)}
    # Exponential retry delay capped at 1 hour. A later claim increments attempts.
    delay_seconds = min(3600, 30 * (2 ** max(0, event.attempts - 1)))
    event.status = "FAILED"
    event.last_error = payload.error
    event.next_attempt_at = datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)
    event.locked_until = None
    db.commit()
    return {"status": "FAILED", "event_id": str(event.id),
            "retry_after_seconds": delay_seconds}



@app.post(
    "/pending-actions/booking",
    tags=["booking lifecycle"],
    dependencies=[Depends(require_api_key)],
)
def prepare_pending_booking(
    payload: PendingBookingRequest,
    db: Session = Depends(salon_db),
):
    try:
        booking = AppointmentCreate(
            customer_name=payload.customer_name,
            customer_phone=payload.customer_phone,
            customer_email=payload.customer_email,
            service_ids=payload.service_ids,
            stylist_id=payload.stylist_id,
            start_at=payload.start_at,
            idempotency_key=f"pending-{__import__('uuid').uuid4()}",
        )

        return prepare_booking_action(
            db=db,
            thread_id=payload.thread_id,
            booking=booking,
        )

    except DomainError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
        )

@app.post(
    "/pending-actions/{action_id}/confirm",
    tags=["booking lifecycle"],
    dependencies=[Depends(require_api_key)],
)
def confirm_pending_booking(
    action_id: UUID,
    payload: PendingActionConfirmation,
    db: Session = Depends(salon_db),
):
    try:
        return confirm_booking_action(
            db=db,
            action_id=action_id,
            thread_id=payload.thread_id,
            token=payload.confirmation_token,
        )

    except DomainError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
        )

@app.post(
    "/pending-actions/{action_id}/reject",
    tags=["booking lifecycle"],
    dependencies=[Depends(require_api_key)],
)
def reject_pending_booking(
    action_id: UUID,
    payload: PendingActionConfirmation,
    db: Session = Depends(salon_db),
):
    try:
        return reject_booking_action(
            db=db,
            action_id=action_id,
            thread_id=payload.thread_id,
            token=payload.confirmation_token,
        )

    except DomainError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
        )
            



def _target_id(db: Session, payload) -> UUID:
    if payload.appointment_id:
        return payload.appointment_id
    return find_customer_appointment(db, payload.booking_reference, payload.customer_phone).id


@app.post("/pending-actions/reschedule", tags=["appointment lifecycle"], dependencies=[Depends(require_api_key)])
def prepare_pending_reschedule(payload: PendingRescheduleRequest, db: Session = Depends(salon_db)):
    try:
        return prepare_reschedule_action(db, payload.thread_id, _target_id(db, payload), payload.new_start_at)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@app.post("/pending-actions/cancellation", tags=["appointment lifecycle"], dependencies=[Depends(require_api_key)])
def prepare_pending_cancellation(payload: PendingCancellationRequest, db: Session = Depends(salon_db)):
    try:
        return prepare_cancellation_action(db, payload.thread_id, _target_id(db, payload), payload.reason)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@app.post("/pending-actions/{action_id}/confirm-change", tags=["appointment lifecycle"], dependencies=[Depends(require_api_key)])
def confirm_pending_change(action_id: UUID, payload: PendingActionConfirmation, db: Session = Depends(salon_db)):
    try:
        return confirm_appointment_action(db, action_id, payload.thread_id, payload.confirmation_token)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
