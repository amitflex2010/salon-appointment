"""What Google Calendar should look like for one appointment.

Built from the appointment's current state, not the event's snapshot, so events
delivered twice or out of order all converge on the same result. The event ID is
derived from the appointment ID, so no earlier response is needed to update or
delete it.
"""
from datetime import datetime, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Appointment, AppointmentService, Customer, Salon, Stylist


def calendar_instruction(db: Session, appointment_id: UUID) -> dict:
    """Return {"action": "upsert" | "delete" | "skip", ...}."""
    appointment = db.get(Appointment, appointment_id)
    # Past appointments are history: leave the calendar as it was.
    if not appointment or appointment.end_at <= datetime.now(timezone.utc):
        return {"action": "skip"}

    salon = db.get(Salon, appointment.salon_id)
    # Each salon has its own calendar. Without one nothing is written: the shared
    # account's main calendar would mix every salon's customers together.
    if not salon.calendar_id:
        return {"action": "skip"}
    stylist = db.get(Stylist, appointment.stylist_id)
    target = {
        "calendar_id": salon.calendar_id,
        # Google accepts caller-chosen IDs made of 0-9 and a-v; a UUID in hex qualifies.
        "event_id": appointment.calendar_event_id or appointment.id.hex,
    }
    if appointment.status == "CANCELLED":
        return {"action": "delete", **target}

    zone = salon.timezone
    customer = db.get(Customer, appointment.customer_id)
    services = ", ".join(db.scalars(select(AppointmentService.service_name).where(
        AppointmentService.appointment_id == appointment.id
    ).order_by(AppointmentService.service_name)))

    def moment(value):
        return {"dateTime": value.astimezone(ZoneInfo(zone)).isoformat(), "timeZone": zone}

    return {
        "action": "upsert",
        **target,
        "body": {
            "summary": f"{salon.name}: {services} - {customer.name} ({stylist.name})",
            "description": (
                f"Reference: {appointment.booking_reference}\n"
                f"Customer: {customer.name}\nPhone: {customer.phone}"
            ),
            "start": moment(appointment.start_at),
            # Includes the clean-up buffer, so the stylist's time is fully blocked.
            "end": moment(appointment.end_at),
            # Revives an event that was deleted earlier.
            "status": "confirmed",
        },
    }
