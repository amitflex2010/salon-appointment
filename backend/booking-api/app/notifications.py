"""Customer email queue.

Rows are written in the same transaction as the appointment change. n8n claims
due rows, marks each one as being sent, sends it and reports back. A row that was
being sent and never reported back is left UNCONFIRMED rather than sent twice.
"""
import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select, or_, update
from sqlalchemy.orm import Session

from .config import settings
from .models import Appointment, AppointmentService, Customer, Notification, Salon, Stylist

logger = logging.getLogger("salon.notifications")

MAX_ATTEMPTS = 5
CODE_MINUTES = 10
UNSENT = ("PENDING", "PROCESSING")


def queue_notifications(db: Session, appointment: Appointment, customer: Customer, kind: str) -> None:
    """kind is CONFIRMATION, RESCHEDULE or CANCELLATION. The caller commits."""
    # Keep writing to the address given when this appointment was booked, so a
    # later booking under the same phone number cannot redirect its emails.
    recipient = db.scalar(
        select(Notification.recipient)
        .where(Notification.appointment_id == appointment.id)
        .order_by(Notification.created_at.desc())
        .limit(1)
    # Only the email given for this booking: the customer record's email can be
    # changed by anyone who books with the same phone number.
    ) or appointment.contact_email
    # Anything unsent now describes an outdated appointment.
    db.execute(
        update(Notification)
        .where(Notification.appointment_id == appointment.id, Notification.status.in_(UNSENT))
        .values(status="CANCELLED", locked_until=None)
    )
    if not recipient:
        return
    now = datetime.now(timezone.utc)
    db.add(Notification(appointment_id=appointment.id, kind=kind, recipient=recipient, due_at=now))
    if kind == "CANCELLATION":
        return
    remind_at = appointment.start_at - timedelta(hours=settings.reminder_hours_before)
    if settings.reminder_hours_before > 0 and remind_at > now:
        db.add(Notification(appointment_id=appointment.id, kind="REMINDER",
                            recipient=recipient, due_at=remind_at))


def _sender(salon: Salon) -> dict:
    """All salons send from one address; each has its own name and reply address."""
    # The name goes inside a quoted header value.
    name = "".join(c for c in (salon.sender_name or salon.name) if c.isprintable() and c not in '"\\<>')
    return {"from_name": name, "reply_to": salon.reply_to or ""}


def _render(db: Session, notification: Notification, appointment: Appointment) -> dict:
    salon = db.get(Salon, notification.salon_id)
    salon_name = salon.name
    tz = ZoneInfo(salon.timezone)
    customer = db.get(Customer, appointment.customer_id)
    stylist = db.get(Stylist, appointment.stylist_id)
    services = list(db.scalars(select(AppointmentService.service_name).where(
        AppointmentService.appointment_id == appointment.id
    ).order_by(AppointmentService.service_name)))
    when = appointment.start_at.astimezone(tz).strftime("%A %d %B %Y at %I:%M %p")
    subject, opening = {
        "CONFIRMATION": ("Your appointment is confirmed", "Your appointment is confirmed."),
        "RESCHEDULE": ("Your appointment has moved", "Your appointment has a new time."),
        "CANCELLATION": ("Your appointment is cancelled", "Your appointment has been cancelled."),
        "REMINDER": ("Appointment reminder", "A reminder about your upcoming appointment."),
    }[notification.kind]
    lines = [
        f"Hello {customer.name},", "", opening, "",
        f"Reference: {appointment.booking_reference}",
        f"When: {when} ({tz.key})",
        f"Services: {', '.join(services)}",
        f"Stylist: {stylist.name}",
        f"Amount: {salon.currency} {appointment.total_amount:.2f}",
    ]
    if notification.kind != "CANCELLATION":
        lines += ["", "To change or cancel, chat with us and give this reference and your phone number."]
    lines += ["", salon_name]
    return {
        "id": str(notification.id),
        "kind": notification.kind,
        "to": notification.recipient,
        **_sender(salon),
        "subject": f"{salon_name}: {subject}",
        "text": "\n".join(lines),
        "attempts": notification.attempts,
    }


def _lease(notification: Notification, now: datetime, lease_seconds: int) -> None:
    notification.status = "PROCESSING"
    notification.attempts += 1
    notification.locked_until = now + timedelta(seconds=lease_seconds)


def claim_notifications(db: Session, batch_size: int, lease_seconds: int) -> list[dict]:
    now = datetime.now(timezone.utc)
    due = list(db.scalars(
        select(Notification).where(or_(
            (Notification.status == "PENDING") & (Notification.due_at <= now),
            (Notification.status == "PROCESSING") & (Notification.locked_until < now),
        )).order_by(Notification.due_at).limit(batch_size).with_for_update(skip_locked=True)
    ))
    claimed = []
    for notification in due:
        if notification.send_started_at:
            notification.status, notification.body = "UNCONFIRMED", None
            logger.warning("Email %s may or may not have been sent; not sending it again", notification.id)
            continue
        if notification.kind == "VERIFICATION":
            if now - notification.created_at > timedelta(minutes=CODE_MINUTES) or notification.attempts >= MAX_ATTEMPTS:
                notification.status, notification.body = "SKIPPED", None
                continue
            _lease(notification, now, lease_seconds)
            salon = db.get(Salon, notification.salon_id)
            claimed.append({"id": str(notification.id), "kind": notification.kind, "to": notification.recipient,
                            **_sender(salon),
                            "subject": f"Your {salon.name} verification code", "text": notification.body,
                            "attempts": notification.attempts})
            continue
        appointment = db.get(Appointment, notification.appointment_id)
        outdated = notification.kind != "CANCELLATION" and (
            appointment.status not in ("PENDING", "CONFIRMED") or appointment.start_at <= now
        )
        if outdated:
            notification.status = "SKIPPED"
            continue
        if notification.attempts >= MAX_ATTEMPTS:
            notification.status = "FAILED"
            continue
        _lease(notification, now, lease_seconds)
        claimed.append(_render(db, notification, appointment))
    db.commit()
    return claimed


def _locked(db: Session, notification_id: UUID) -> Notification | None:
    return db.scalar(select(Notification).where(Notification.id == notification_id).with_for_update())


def start_sending(db: Session, notification_id: UUID) -> bool | None:
    """True once, for the caller that should now send this email."""
    notification = _locked(db, notification_id)
    if not notification:
        return None
    if notification.status != "PROCESSING" or notification.send_started_at:
        return False
    notification.send_started_at = datetime.now(timezone.utc)
    db.commit()
    return True


def mark_sent(db: Session, notification_id: UUID) -> str | None:
    notification = _locked(db, notification_id)
    if not notification:
        return None
    if notification.status != "SENT":
        notification.status = "SENT"
        notification.body = None  # a sent code is not kept
        notification.sent_at = datetime.now(timezone.utc)
        notification.locked_until = None
        notification.last_error = None
        db.commit()
    return notification.status


def mark_failed(db: Session, notification_id: UUID, error: str) -> str | None:
    notification = _locked(db, notification_id)
    if not notification:
        return None
    if notification.status == "PROCESSING":
        notification.last_error = error
        notification.locked_until = None
        # The mail server refused it, so trying again cannot duplicate it.
        notification.send_started_at = None
        if notification.attempts >= MAX_ATTEMPTS:
            notification.status, notification.body = "FAILED", None
        else:
            notification.status = "PENDING"
            delay = min(3600, 60 * 2 ** max(0, notification.attempts - 1))
            notification.due_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
        db.commit()
    return notification.status
