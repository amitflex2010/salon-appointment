"""The super administrator: salons, their settings and their staff logins.

These sessions carry no salon, so row-level security keeps every salon's
customers and bookings out of reach. Managing a salon's logins scopes the session
to that salon for the login table only.
"""
import secrets
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import tokens
from .admin import (PasswordChange, _save, audit, change_password, hash_password, session_reply, sign_in,
                    signed_in)
from .database import get_db
from .models import AdminUser, PlatformUser, Salon
from .salons import clean_calendar_id, salon_db, current_salon
from .schemas import valid_email
from .secrets_box import EncryptionKeyError, decrypt, encrypt
from .security import require_api_key

router = APIRouter(prefix="/platform", tags=["platform"])
# What anyone may know, and what the chat agent needs.
public_router = APIRouter(tags=["salons"])


@public_router.get("/salons")
def salon_list(db: Session = Depends(get_db)):
    rows = db.scalars(select(Salon).where(Salon.is_active.is_(True)).order_by(Salon.name))
    return [{"id": str(s.id), "name": s.name, "timezone": s.timezone, "currency": s.currency,
             "chat_enabled": bool(s.openai_key_encrypted)} for s in rows]


@public_router.get("/internal/salons/current/chat", dependencies=[Depends(require_api_key)],
                   tags=["internal integrations"])
def chat_settings(db: Session = Depends(salon_db)):
    """For the chat agent only: it includes the salon's OpenAI key."""
    salon = current_salon(db)
    try:
        key = decrypt(salon.openai_key_encrypted) if salon.openai_key_encrypted else None
    except EncryptionKeyError as exc:
        raise HTTPException(503, str(exc))
    return {"id": str(salon.id), "name": salon.name, "timezone": salon.timezone, "currency": salon.currency,
            "openai_api_key": key, "llm_model": salon.llm_model,
            "chat_limit_per_minute": salon.chat_limit_per_minute}


# ---- Signing in

class Login(BaseModel):
    username: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=1, max_length=200)


@router.post("/login")
def login(payload: Login, db: Session = Depends(get_db)):
    user = sign_in(db, PlatformUser, payload.username, payload.password, "platform.login")
    return session_reply("platform", user, {})


def platform_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> PlatformUser:
    claims = tokens.read("platform", tokens.bearer(authorization))
    if not claims:
        raise HTTPException(401, "Platform sign-in required")
    return signed_in(db, PlatformUser, claims)


def require_platform(user: PlatformUser = Depends(platform_user)) -> str:
    if user.must_change_password:
        raise HTTPException(403, "Change your temporary password first")
    return f"platform:{user.username}"


@router.post("/password")
def set_password(payload: PasswordChange, user: PlatformUser = Depends(platform_user),
                 db: Session = Depends(get_db)):
    return change_password(db, user, payload, "platform", {})


# ---- Salons

class SalonIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)
    currency: str = Field(default="INR", pattern="^[A-Z]{3}$")
    slot_interval_minutes: int = Field(default=30, ge=5, le=240)
    is_active: bool = True
    sender_name: str | None = Field(default=None, max_length=120)
    reply_to: str | None = Field(default=None, max_length=255)
    calendar_id: str | None = Field(default=None, max_length=300)
    llm_model: str | None = Field(default=None, max_length=80)
    chat_limit_per_minute: int | None = Field(default=None, ge=1, le=10_000)
    booking_limit_per_minute: int | None = Field(default=None, ge=1, le=10_000)
    # Write-only. Left out keeps the stored key, "" removes it.
    openai_api_key: str | None = Field(default=None, max_length=500)

    @field_validator("timezone")
    @classmethod
    def known_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Unknown timezone, for example Asia/Kolkata") from exc
        return value

    _reply_to = field_validator("reply_to")(valid_email)


def _row(salon: Salon) -> dict:
    fields = ("name", "timezone", "currency", "slot_interval_minutes", "is_active", "sender_name", "reply_to",
              "calendar_id", "llm_model", "chat_limit_per_minute", "booking_limit_per_minute")
    return {"id": str(salon.id), **{f: getattr(salon, f) for f in fields},
            "has_openai_key": bool(salon.openai_key_encrypted)}


def _apply(salon: Salon, payload: SalonIn) -> dict:
    """Copies the form onto the salon; returns what is safe to record."""
    values = payload.model_dump(exclude={"openai_api_key"})
    values = {k: (None if v == "" else v) for k, v in values.items()}
    values["calendar_id"] = clean_calendar_id(values["calendar_id"])
    for key, value in values.items():
        setattr(salon, key, value)
    if payload.openai_api_key is not None:
        key = payload.openai_api_key.strip()
        try:
            salon.openai_key_encrypted = encrypt(key) if key else None
        except EncryptionKeyError as exc:
            raise HTTPException(503, str(exc))
        values["openai_api_key"] = "changed" if key else "removed"
    return values


DUPLICATE = "Another salon already has that name or calendar"


def _salon(db: Session, salon_id: UUID) -> Salon:
    salon = db.get(Salon, salon_id)
    if not salon:
        raise HTTPException(404, "Salon not found")
    return salon


@router.get("/salons")
def salons(actor: str = Depends(require_platform), db: Session = Depends(get_db)):
    return [_row(s) for s in db.scalars(select(Salon).order_by(Salon.name))]


@router.post("/salons", status_code=201)
def create_salon(payload: SalonIn, actor: str = Depends(require_platform), db: Session = Depends(get_db)):
    salon = Salon()
    details = _apply(salon, payload)
    db.add(salon)
    audit(db, actor, "salon.create", payload.name, details)
    _save(db, DUPLICATE)
    return _row(salon)


@router.put("/salons/{salon_id}")
def update_salon(salon_id: UUID, payload: SalonIn, actor: str = Depends(require_platform),
                 db: Session = Depends(get_db)):
    salon = _salon(db, salon_id)
    details = _apply(salon, payload)
    audit(db, actor, "salon.update", salon_id, details)
    _save(db, DUPLICATE)
    return _row(salon)


# ---- Staff logins

class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=60, pattern=r"^[A-Za-z0-9._@-]+$")


def _enter(db: Session, salon_id: UUID) -> None:
    """Scope the session to the salon whose logins are being managed."""
    _salon(db, salon_id)
    db.commit()
    db.info["salon_id"] = salon_id


def _temporary(user: AdminUser) -> str:
    password = secrets.token_urlsafe(12)
    user.password_hash = hash_password(password)
    user.must_change_password = True
    return password


def _user_row(user: AdminUser) -> dict:
    return {"id": str(user.id), "username": user.username, "must_change_password": user.must_change_password}


@router.get("/salons/{salon_id}/users")
def users(salon_id: UUID, actor: str = Depends(require_platform), db: Session = Depends(get_db)):
    _enter(db, salon_id)
    return [_user_row(u) for u in db.scalars(select(AdminUser).order_by(AdminUser.username))]


@router.post("/salons/{salon_id}/users", status_code=201)
def create_user(salon_id: UUID, payload: UserIn, actor: str = Depends(require_platform),
                db: Session = Depends(get_db)):
    _enter(db, salon_id)
    user = AdminUser(username=payload.username)
    password = _temporary(user)
    db.add(user)
    audit(db, actor, "user.create", payload.username)
    _save(db, "That salon already has a user with this name")
    # Shown once; only its hash is stored.
    return {**_user_row(user), "temporary_password": password}


def _user(db: Session, user_id: UUID) -> AdminUser:
    user = db.get(AdminUser, user_id)
    if not user:
        raise HTTPException(404, "User not found")
    return user


@router.post("/salons/{salon_id}/users/{user_id}/reset")
def reset_user(salon_id: UUID, user_id: UUID, actor: str = Depends(require_platform),
               db: Session = Depends(get_db)):
    _enter(db, salon_id)
    user = _user(db, user_id)
    password = _temporary(user)
    audit(db, actor, "user.reset", user.username)
    db.commit()
    return {**_user_row(user), "temporary_password": password}


@router.delete("/salons/{salon_id}/users/{user_id}")
def delete_user(salon_id: UUID, user_id: UUID, actor: str = Depends(require_platform),
                db: Session = Depends(get_db)):
    _enter(db, salon_id)
    user = _user(db, user_id)
    audit(db, actor, "user.delete", user.username)
    db.delete(user)
    db.commit()
    return {"ok": True}
