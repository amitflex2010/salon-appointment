"""Which salon a request is for."""
from uuid import UUID

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db, system_session
from .models import Salon


def use_salon(db: Session, salon_id: UUID) -> Salon:
    """Limit this session to one active salon. Call before reading anything else."""
    db.rollback()  # the next transaction starts with the new salon
    db.info["salon_id"] = salon_id
    salon = db.get(Salon, salon_id, populate_existing=True)
    if not salon or not salon.is_active:
        db.info.pop("salon_id")
        db.rollback()
        raise HTTPException(404, "Salon not found")
    return salon


def salon_db(x_salon_id: UUID | None = Header(default=None), db: Session = Depends(get_db)) -> Session:
    """For service-to-service and public calls, which name the salon in a header."""
    if not x_salon_id:
        raise HTTPException(400, "Choose a salon (X-Salon-ID header)")
    use_salon(db, x_salon_id)
    return db


def current_salon(db: Session) -> Salon:
    return db.get(Salon, db.info["salon_id"])


def clean_calendar_id(value: str | None) -> str | None:
    """Blank means no calendar. The shared account's own calendar is never a salon's."""
    value = (value or "").strip()
    if not value:
        return None
    shared = (settings.shared_calendar_account or "").strip().lower()
    if value.lower() == "primary" or (shared and value.lower() == shared):
        raise HTTPException(422, "That is the shared main calendar. Use a calendar of this salon's own.")
    return value


def booking_limit(salon_id: str) -> int | None:
    try:
        with system_session() as db:
            salon = db.get(Salon, UUID(salon_id))
            return salon.booking_limit_per_minute if salon else None
    except Exception:  # a limit lookup must never break a request
        return None
