"""Customer "My account".

A one-time code proves control of an email address. It unlocks only the bookings
made with that address under that phone number, so booking with someone else's
phone number never exposes their history.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from . import tokens
from .database import get_db
from .salons import salon_db, use_salon
from .models import (Appointment, Customer, CustomerProfile, Notification, OutboxEvent,
                     PendingAction, Stylist, VerificationCode)
from .notifications import CODE_MINUTES
from .phone import normalize_phone
from .schemas import valid_email
from .services import ACTIVE_STATUSES, describe_appointment

router = APIRouter(prefix="/account", tags=["customer account"])

CODES_PER_WINDOW = 3
WINDOW_MINUTES = 15
CODE_ATTEMPTS = 5
SESSION_SECONDS = 30 * 60


class Identity(BaseModel):
    phone: str = Field(min_length=7, max_length=20)
    email: str = Field(min_length=3, max_length=255)

    _phone = field_validator("phone")(normalize_phone)

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        email = valid_email(value)
        if not email:
            raise ValueError("email is required")
        return email.lower()


class Verification(Identity):
    code: str = Field(pattern=r"^\d{6}$")


class Preferences(BaseModel):
    preferred_stylist_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=500)
    marketing_consent: bool = False


def _hash(code_id: UUID, code: str) -> str:
    return hashlib.sha256(f"{code_id}:{code}".encode()).hexdigest()


def _mine(customer_id: UUID, email: str):
    return select(Appointment).where(
        Appointment.customer_id == customer_id, func.lower(Appointment.contact_email) == email)


@router.post("/code", status_code=202)
def request_code(payload: Identity, db: Session = Depends(salon_db)):
    now = datetime.now(timezone.utc)
    recent = db.scalar(select(func.count()).select_from(VerificationCode).where(
        VerificationCode.email == payload.email,
        VerificationCode.created_at > now - timedelta(minutes=WINDOW_MINUTES)))
    if recent >= CODES_PER_WINDOW:
        raise HTTPException(429, "Too many codes requested. Please wait a few minutes.")

    customer = db.scalar(select(Customer).where(Customer.phone == payload.phone))
    matches = customer and db.scalar(_mine(customer.id, payload.email).limit(1))
    code_id, code = uuid4(), f"{secrets.randbelow(1_000_000):06d}"
    db.add(VerificationCode(
        id=code_id, phone=payload.phone, email=payload.email,
        code_hash=_hash(code_id, code) if matches else None,
        expires_at=now + timedelta(minutes=CODE_MINUTES)))
    if matches:
        db.add(Notification(
            kind="VERIFICATION", recipient=payload.email, due_at=now,
            body=f"Your verification code is {code}. It expires in {CODE_MINUTES} minutes.\n\n"
                 "If you did not ask for it, you can ignore this email."))
    db.commit()
    # The same answer either way, so bookings cannot be probed.
    return {"ok": True, "expires_in_minutes": CODE_MINUTES}


@router.post("/verify")
def verify_code(payload: Verification, db: Session = Depends(salon_db)):
    now = datetime.now(timezone.utc)
    record = db.scalar(
        select(VerificationCode)
        .where(VerificationCode.phone == payload.phone, VerificationCode.email == payload.email)
        .order_by(VerificationCode.created_at.desc()).limit(1).with_for_update())
    wrong = HTTPException(401, "That code is wrong or has expired")
    if not record or record.consumed_at or record.expires_at <= now or record.attempts >= CODE_ATTEMPTS:
        raise wrong
    record.attempts += 1
    if not record.code_hash or not hmac.compare_digest(record.code_hash, _hash(record.id, payload.code)):
        db.commit()
        raise wrong
    record.consumed_at = now
    customer = db.scalar(select(Customer).where(Customer.phone == payload.phone))
    db.commit()
    claims = {"salon": str(db.info["salon_id"]), "customer": str(customer.id), "email": payload.email}
    token = tokens.issue("account", claims, SESSION_SECONDS)
    return {"token": token, "expires_in": SESSION_SECONDS}


def current(authorization: str | None = Header(default=None), db: Session = Depends(get_db)):
    claims = tokens.read("account", tokens.bearer(authorization))
    # The salon comes from the signed token, never from the request.
    if not claims or "salon" not in claims:
        raise HTTPException(401, "Please verify again")
    use_salon(db, UUID(claims["salon"]))
    customer = db.get(Customer, UUID(claims["customer"]))
    # Erasing removes the email from every booking, which also ends the session.
    if not customer or not db.scalar(_mine(customer.id, claims["email"]).limit(1)):
        raise HTTPException(401, "Please verify again")
    return customer, claims["email"]


def _account(db: Session, customer: Customer, email: str) -> dict:
    now = datetime.now(timezone.utc)
    rows = list(db.scalars(_mine(customer.id, email).order_by(Appointment.start_at)))
    upcoming = [a for a in rows if a.status in ACTIVE_STATUSES and a.end_at > now]
    past = [a for a in reversed(rows) if a not in upcoming][:50]
    profile = db.get(CustomerProfile, (customer.id, email))
    return {
        "name": customer.name, "phone": customer.phone, "email": email,
        "preferences": {
            "preferred_stylist_id": str(profile.preferred_stylist_id) if profile and profile.preferred_stylist_id else None,
            "notes": profile.notes if profile else None,
            "marketing_consent": bool(profile and profile.marketing_consent),
        },
        "upcoming": [describe_appointment(db, a) for a in upcoming],
        "past": [describe_appointment(db, a) for a in past],
    }


@router.get("/stylists")
def stylist_names(db: Session = Depends(salon_db)):
    """Names only, for the preference list: no contact details."""
    return [{"id": str(s.id), "name": s.name} for s in db.scalars(
        select(Stylist).where(Stylist.is_active.is_(True)).order_by(Stylist.name))]


@router.get("/me")
def me(who=Depends(current), db: Session = Depends(get_db)):
    return _account(db, *who)


@router.patch("/me")
def update_preferences(payload: Preferences, who=Depends(current), db: Session = Depends(get_db)):
    customer, email = who
    if payload.preferred_stylist_id and not db.get(Stylist, payload.preferred_stylist_id):
        raise HTTPException(422, "Unknown stylist")
    profile = db.get(CustomerProfile, (customer.id, email))
    if not profile:
        profile = CustomerProfile(customer_id=customer.id, email=email, marketing_consent=False)
        db.add(profile)
    if payload.marketing_consent != profile.marketing_consent:
        profile.consent_at = datetime.now(timezone.utc)
    profile.preferred_stylist_id = payload.preferred_stylist_id
    profile.notes = payload.notes
    profile.marketing_consent = payload.marketing_consent
    db.commit()
    return _account(db, customer, email)


def erase(db: Session, customer: Customer, email: str) -> None:
    """Remove the personal data tied to this email. Booking amounts and times remain."""
    rows = list(db.scalars(_mine(customer.id, email)))
    ids = [a.id for a in rows]
    for event in db.scalars(select(OutboxEvent).where(OutboxEvent.aggregate_id.in_(ids))):
        event.payload = {**event.payload, "customer_name": "Deleted customer",
                         "customer_email": None, "customer_phone": None, "cancellation_reason": None}
    for action in db.scalars(select(PendingAction).where(PendingAction.appointment_id.in_(ids))):
        action.action_payload = {}
    db.execute(delete(Notification).where(
        Notification.appointment_id.in_(ids) | (func.lower(Notification.recipient) == email)))
    db.execute(delete(VerificationCode).where(VerificationCode.email == email))
    db.execute(delete(CustomerProfile).where(
        CustomerProfile.customer_id == customer.id, CustomerProfile.email == email))
    db.execute(update(Appointment).where(Appointment.id.in_(ids))
               .values(contact_email=None, cancellation_reason=None))
    others = db.scalar(select(func.count()).select_from(Appointment).where(
        Appointment.customer_id == customer.id, Appointment.id.not_in(ids)))
    if customer.email and customer.email.lower() == email:
        customer.email = None
    # Keep the record only while bookings under another email still need it.
    if not others:
        customer.name, customer.email, customer.staff_notes = "Deleted customer", None, None
        customer.phone = f"del-{secrets.token_hex(6)}"


@router.delete("/me")
def delete_me(who=Depends(current), db: Session = Depends(get_db)):
    customer, email = who
    upcoming = db.scalar(_mine(customer.id, email).where(
        Appointment.status.in_(ACTIVE_STATUSES), Appointment.end_at > datetime.now(timezone.utc)).limit(1))
    if upcoming:
        raise HTTPException(409, "Please cancel your upcoming appointments first")
    erase(db, customer, email)
    db.commit()
    return {"ok": True}
