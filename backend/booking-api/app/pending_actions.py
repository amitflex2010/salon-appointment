import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import PendingAction, Appointment, Stylist, AppointmentService
from .schemas import AppointmentCreate
from .services import (
    DomainError,
    create_appointment,
    reschedule_appointment,
    cancel_appointment,
    get_selected_services,
    service_totals,
    stylist_can_perform,
    get_timezone,
    is_within_schedule,
    calculate_end,
    has_conflict,
    check_booking_window,
    check_changeable,
    describe_appointment,
)

TOKEN_TTL_MINUTES = 5


def _canonical_hash(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def prepare_booking_action(db: Session, thread_id: str, booking: AppointmentCreate) -> dict:
    services = get_selected_services(db, booking.service_ids)
    stylist = db.get(Stylist, booking.stylist_id)
    if not stylist or not stylist.is_active:
        raise DomainError(404, "Stylist not found or inactive")
    if not stylist_can_perform(db, stylist.id, services):
        raise DomainError(422, "Selected stylist does not provide every selected service")

    start_at = booking.start_at.astimezone(timezone.utc)
    end_at = calculate_end(start_at, services)
    check_booking_window(db, start_at)
    if not is_within_schedule(db, stylist.id, start_at, end_at):
        raise DomainError(409, "Requested time is outside the stylist's working hours")
    if has_conflict(db, stylist.id, start_at, end_at):
        raise DomainError(409, "Requested slot is no longer available")

    action_id = uuid4()
    idempotency_key = f"salon-pending-{action_id.hex}"
    payload = {
        "customer_name": booking.customer_name,
        "customer_phone": booking.customer_phone,
        "customer_email": booking.customer_email,
        "service_ids": [str(x) for x in booking.service_ids],
        "stylist_id": str(booking.stylist_id),
        "start_at": booking.start_at.isoformat(),
        "idempotency_key": idempotency_key,
    }
    token = secrets.token_urlsafe(32)
    action = PendingAction(
        id=action_id,
        thread_id=thread_id,
        action_type="BOOK",
        action_payload=payload,
        payload_hash=_canonical_hash(payload),
        confirmation_token_hash=hashlib.sha256(token.encode()).hexdigest(),
        idempotency_key=idempotency_key,
        status="PENDING",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=TOKEN_TTL_MINUTES),
    )
    db.add(action)
    db.commit()

    _, price, customer_minutes = service_totals(services)
    return {
        "ok": True,
        "action_id": str(action.id),
        "confirmation_token": token,
        "status": action.status,
        "expires_at": action.expires_at.isoformat(),
        "summary": {
            "customer_name": booking.customer_name,
            "customer_phone": booking.customer_phone,
            "customer_email": booking.customer_email,
            "services": [{"id": str(s.id), "name": s.name} for s in services],
            "stylist": stylist.name,
            "stylist_id": str(stylist.id),
            "start_at": booking.start_at.isoformat(),
            "duration_minutes": customer_minutes,
            "total_amount": str(price),
        },
        "instruction": "Show the summary and ask for explicit confirmation. Do not expose the confirmation token to the customer.",
    }


def confirm_booking_action(db: Session, action_id: UUID, thread_id: str, token: str) -> dict:
    action = db.scalar(
        select(PendingAction).where(PendingAction.id == action_id).with_for_update()
    )
    if not action:
        raise DomainError(404, "Pending action not found")
    if action.thread_id != thread_id:
        raise DomainError(403, "Pending action belongs to a different conversation")
    supplied_hash = hashlib.sha256(token.encode()).hexdigest()
    if not secrets.compare_digest(action.confirmation_token_hash, supplied_hash):
        raise DomainError(403, "Invalid confirmation token")

    if action.status == "EXECUTED" and action.appointment_id:
        appointment = db.get(Appointment, action.appointment_id)
        return {"ok": True, "status": "EXECUTED", "appointment": _appointment_result(appointment)}

    if action.status != "PENDING":
        raise DomainError(409, f"Pending action is {action.status.lower()}")
    now = datetime.now(timezone.utc)
    if action.expires_at <= now:
        action.status = "EXPIRED"
        action.updated_at = now
        db.commit()
        raise DomainError(410, "Confirmation token has expired. Prepare the booking again.")

    payload = dict(action.action_payload)
    if _canonical_hash(payload) != action.payload_hash:
        raise DomainError(409, "Pending booking payload integrity check failed")

    booking = AppointmentCreate(**payload)
    action.confirmed_at = now
    # create_appointment uses this action's unique idempotency key. If a retry
    # occurs after an ambiguous response, it returns the already-created booking.
    appointment = create_appointment(db, booking)
    action.status = "EXECUTED"
    action.appointment_id = appointment.id
    action.executed_at = datetime.now(timezone.utc)
    action.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True, "status": "EXECUTED", "appointment": _appointment_result(appointment)}


def reject_booking_action(db: Session, action_id: UUID, thread_id: str, token: str) -> dict:
    action = db.scalar(select(PendingAction).where(PendingAction.id == action_id).with_for_update())
    if not action:
        raise DomainError(404, "Pending action not found")
    if action.thread_id != thread_id:
        raise DomainError(403, "Pending action belongs to a different conversation")
    supplied_hash = hashlib.sha256(token.encode()).hexdigest()
    if not secrets.compare_digest(action.confirmation_token_hash, supplied_hash):
        raise DomainError(403, "Invalid confirmation token")
    if action.status == "PENDING":
        action.status = "REJECTED"
        action.updated_at = datetime.now(timezone.utc)
        db.commit()
    return {"ok": True, "status": action.status, "action_id": str(action.id)}


def _appointment_result(appointment: Appointment | None) -> dict:
    if appointment is None:
        return {}
    return {
        "booking_id": str(appointment.id),
        "booking_reference": appointment.booking_reference,
        "status": appointment.status,
        "start_at": appointment.start_at.isoformat(),
        "end_at": appointment.end_at.isoformat(),
        "total_amount": str(appointment.total_amount),
    }


def _prepare_appointment_action(db: Session, thread_id: str, action_type: str,
                                payload: dict, appointment_id: UUID) -> dict:
    appointment = db.scalar(select(Appointment).where(Appointment.id == appointment_id))
    if not appointment:
        raise DomainError(404, "Appointment not found")
    check_changeable(appointment)
    if action_type == "RESCHEDULE":
        new_start = datetime.fromisoformat(payload["new_start_at"]).astimezone(timezone.utc)
        service_rows = list(db.scalars(select(AppointmentService).where(
            AppointmentService.appointment_id == appointment.id
        )))
        total_minutes = sum(row.duration_minutes + row.buffer_minutes for row in service_rows)
        new_end = new_start + timedelta(minutes=total_minutes)
        check_booking_window(db, new_start)
        if not is_within_schedule(db, appointment.stylist_id, new_start, new_end):
            raise DomainError(409, "Requested time is outside the stylist's working hours")
        if has_conflict(db, appointment.stylist_id, new_start, new_end, appointment.id):
            raise DomainError(409, "Requested slot is unavailable")
    action_id = uuid4()
    token = secrets.token_urlsafe(32)
    idem = f"salon-pending-{action_id.hex}"
    action_payload = {**payload, "idempotency_key": idem}
    action = PendingAction(
        id=action_id, thread_id=thread_id, action_type=action_type,
        action_payload=action_payload, payload_hash=_canonical_hash(action_payload),
        confirmation_token_hash=hashlib.sha256(token.encode()).hexdigest(),
        idempotency_key=idem, status="PENDING",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=TOKEN_TTL_MINUTES),
        appointment_id=appointment.id,
    )
    db.add(action)
    db.commit()
    return {
        "ok": True, "action_id": str(action.id), "confirmation_token": token,
        "action_type": action_type, "status": action.status,
        "expires_at": action.expires_at.isoformat(),
        "summary": {
            "appointment_id": str(appointment.id), **payload,
            "current": describe_appointment(db, appointment),
        },
        "instruction": "Show this summary and obtain explicit customer confirmation. Never reveal the confirmation token.",
    }


def prepare_reschedule_action(db: Session, thread_id: str, appointment_id: UUID,
                              new_start_at: datetime) -> dict:
    return _prepare_appointment_action(db, thread_id, "RESCHEDULE", {
        "appointment_id": str(appointment_id), "new_start_at": new_start_at.isoformat()
    }, appointment_id)


def prepare_cancellation_action(db: Session, thread_id: str, appointment_id: UUID,
                                 reason: str | None = None) -> dict:
    return _prepare_appointment_action(db, thread_id, "CANCEL", {
        "appointment_id": str(appointment_id), "reason": reason
    }, appointment_id)


def confirm_appointment_action(db: Session, action_id: UUID, thread_id: str, token: str) -> dict:
    action = db.scalar(select(PendingAction).where(PendingAction.id == action_id).with_for_update())
    if not action:
        raise DomainError(404, "Pending action not found")
    if action.thread_id != thread_id:
        raise DomainError(403, "Pending action belongs to a different conversation")
    supplied_hash = hashlib.sha256(token.encode()).hexdigest()
    if not secrets.compare_digest(action.confirmation_token_hash, supplied_hash):
        raise DomainError(403, "Invalid confirmation token")
    if action.status == "EXECUTED":
        return {"ok": True, "status": "EXECUTED", "action_type": action.action_type,
                "appointment_id": str(action.appointment_id)}
    if action.status != "PENDING":
        raise DomainError(409, f"Pending action is {action.status.lower()}")
    now = datetime.now(timezone.utc)
    if action.expires_at <= now:
        action.status = "EXPIRED"
        db.commit()
        raise DomainError(410, "Confirmation token has expired. Prepare the action again.")
    if _canonical_hash(action.action_payload) != action.payload_hash:
        raise DomainError(409, "Pending action payload integrity check failed")
    payload = action.action_payload
    if action.action_type == "RESCHEDULE":
        # commit=False: the change and the action's status are saved together,
        # while this action's row lock is still held.
        appointment = reschedule_appointment(db, UUID(payload["appointment_id"]),
                                             datetime.fromisoformat(payload["new_start_at"]),
                                             commit=False)
    elif action.action_type == "CANCEL":
        appointment = cancel_appointment(db, UUID(payload["appointment_id"]), payload.get("reason"),
                                         commit=False)
    else:
        raise DomainError(422, "Unsupported pending action type")
    action.status = "EXECUTED"
    action.confirmed_at = now
    action.executed_at = datetime.now(timezone.utc)
    action.updated_at = datetime.now(timezone.utc)
    action.appointment_id = appointment.id
    db.commit()
    return {"ok": True, "status": "EXECUTED", "action_type": action.action_type,
            "booking_reference": appointment.booking_reference,
            "appointment_id": str(appointment.id), "appointment_status": appointment.status,
            "start_at": appointment.start_at.isoformat(), "end_at": appointment.end_at.isoformat()}
