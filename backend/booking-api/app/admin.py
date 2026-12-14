"""Salon management and reporting. Uses its own credentials, never the agent's API key."""
import hashlib
import secrets
from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import tokens
from .config import settings
from .database import get_db
from .salons import clean_calendar_id, current_salon, use_salon
from .models import (AdminAudit, AdminUser, Appointment, AppointmentService, Customer, CustomerProfile,
                     SalonHoliday, Service, StaffLeave, StaffSchedule, StaffService, Stylist)
from .services import (ACTIVE_STATUSES, DomainError, cancel_appointment, describe_appointment,
                       get_timezone, is_holiday, is_within_schedule, stylist_can_perform)

router = APIRouter(prefix="/admin", tags=["admin"])

SESSION_SECONDS = 8 * 3600
FAILED_LOGINS = 5


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    salt = bytes.fromhex(stored.split("$")[0])
    return secrets.compare_digest(hash_password(password, salt), stored)


def audit(db: Session, actor: str, action: str, target=None, details: dict | None = None) -> None:
    db.add(AdminAudit(actor=actor, action=action, target=str(target) if target else None, details=details))


def _fingerprint(user) -> str:
    """Part of the stored hash: a new password ends the sessions made with the old one."""
    return user.password_hash[-16:]


def sign_in(db: Session, model, username: str, password: str, action: str):
    """The user for a correct password. Repeated failures lock the name out for a while."""
    since = datetime.now(timezone.utc) - timedelta(minutes=15)
    failures = db.scalar(select(func.count()).select_from(AdminAudit).where(
        AdminAudit.actor == username, AdminAudit.action == f"{action}.failed", AdminAudit.created_at > since))
    if failures >= FAILED_LOGINS:
        raise HTTPException(429, "Too many failed sign-ins. Try again in 15 minutes.")
    user = db.scalar(select(model).where(model.username == username))
    if not user or not check_password(password, user.password_hash):
        audit(db, username, f"{action}.failed")
        db.commit()
        raise HTTPException(401, "Wrong username or password")
    audit(db, user.username, action)
    db.commit()
    return user


def session_reply(purpose: str, user, extra: dict) -> dict:
    token = tokens.issue(purpose, {**extra, "user": user.username, "v": _fingerprint(user)}, SESSION_SECONDS)
    return {"token": token, "username": user.username, "must_change_password": user.must_change_password}


def signed_in(db: Session, model, claims: dict):
    # Looked up each time, so removing a user or changing a password ends access at once.
    user = db.scalar(select(model).where(model.username == claims["user"]))
    if not user or claims.get("v") != _fingerprint(user):
        raise HTTPException(401, "Sign in again")
    return user


def change_password(db: Session, user, payload: "PasswordChange", purpose: str, extra: dict) -> dict:
    if not check_password(payload.current_password, user.password_hash):
        raise HTTPException(403, "The current password is wrong")
    if payload.current_password == payload.new_password:
        raise HTTPException(422, "Choose a different password")
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    audit(db, user.username, "password.changed")
    db.commit()
    return session_reply(purpose, user, extra)


def staff_member(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> AdminUser:
    """The signed-in staff member, with the session limited to their salon."""
    claims = tokens.read("admin", tokens.bearer(authorization))
    if not claims or "salon" not in claims:
        raise HTTPException(401, "Admin sign-in required")
    use_salon(db, UUID(claims["salon"]))
    return signed_in(db, AdminUser, claims)


def require_admin(authorization: str | None = Header(default=None),
                  x_admin_key: str | None = Header(default=None),
                  x_salon_id: UUID | None = Header(default=None),
                  db: Session = Depends(get_db)) -> str:
    """Returns who is acting, for the audit trail."""
    if x_admin_key and settings.admin_api_key and secrets.compare_digest(x_admin_key, settings.admin_api_key):
        if not x_salon_id:
            raise HTTPException(400, "Choose a salon (X-Salon-ID header)")
        use_salon(db, x_salon_id)
        return "api-key"
    user = staff_member(authorization, db)
    if user.must_change_password:
        raise HTTPException(403, "Change your temporary password first")
    return user.username


class Login(BaseModel):
    salon_id: UUID
    username: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=1, max_length=200)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=12, max_length=200)


@router.post("/login")
def login(payload: Login, db: Session = Depends(get_db)):
    use_salon(db, payload.salon_id)
    user = sign_in(db, AdminUser, payload.username, payload.password, "login")
    return session_reply("admin", user, {"salon": str(payload.salon_id)})


@router.post("/password")
def set_password(payload: PasswordChange, user: AdminUser = Depends(staff_member), db: Session = Depends(get_db)):
    return change_password(db, user, payload, "admin", {"salon": str(db.info["salon_id"])})


# ---- The salon's own details

class SalonDetails(BaseModel):
    calendar_id: str | None = Field(default=None, max_length=300)


def _salon_row(db: Session) -> dict:
    salon = current_salon(db)
    return {"id": str(salon.id), "name": salon.name, "timezone": salon.timezone, "currency": salon.currency,
            "calendar_id": salon.calendar_id}


@router.get("/salon")
def salon_details(actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    return _salon_row(db)


@router.put("/salon")
def update_salon_details(payload: SalonDetails, actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    current_salon(db).calendar_id = clean_calendar_id(payload.calendar_id)
    audit(db, actor, "salon.calendar", db.info["salon_id"], {"calendar_id": payload.calendar_id})
    _save(db, "Another salon already uses that calendar")
    return _salon_row(db)


def _get(db: Session, model, key, label: str):
    row = db.get(model, key)
    if not row:
        raise HTTPException(404, f"{label} not found")
    return row


def _save(db: Session, duplicate: str) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, duplicate) from exc


def affected_appointments(db: Session, stylist_id: UUID | None = None) -> list[dict]:
    """Upcoming bookings the current set-up can no longer honour. They are reported, never dropped."""
    tz = get_timezone(db)
    query = select(Appointment).where(
        Appointment.status.in_(ACTIVE_STATUSES), Appointment.end_at > datetime.now(timezone.utc))
    if stylist_id:
        query = query.where(Appointment.stylist_id == stylist_id)
    found = []
    for appointment in db.scalars(query.order_by(Appointment.start_at)):
        stylist = db.get(Stylist, appointment.stylist_id)
        services = list(db.scalars(select(Service).join(
            AppointmentService, AppointmentService.service_id == Service.id
        ).where(AppointmentService.appointment_id == appointment.id)))
        reasons = []
        if is_holiday(db, appointment.start_at.astimezone(tz).date()):
            reasons.append("salon holiday")
        elif not is_within_schedule(db, stylist.id, appointment.start_at, appointment.end_at):
            reasons.append("outside working hours")
        if db.scalar(select(StaffLeave.id).where(
                StaffLeave.stylist_id == stylist.id, StaffLeave.starts_at < appointment.end_at,
                StaffLeave.ends_at > appointment.start_at).limit(1)):
            reasons.append("stylist on leave")
        if not stylist.is_active:
            reasons.append("stylist inactive")
        if not stylist_can_perform(db, stylist.id, services):
            reasons.append("stylist no longer offers a booked service")
        if reasons:
            found.append({**_appointment_row(db, appointment), "reasons": reasons})
    return found


# ---- Services

class ServiceIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    category: str = Field(min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=1000)
    duration_minutes: int = Field(gt=0, le=600)
    buffer_minutes: int = Field(default=0, ge=0, le=120)
    price: float = Field(ge=0, le=10_000_000)
    is_active: bool = True


def _service_row(s: Service) -> dict:
    return {"id": str(s.id), "name": s.name, "category": s.category, "description": s.description,
            "duration_minutes": s.duration_minutes, "buffer_minutes": s.buffer_minutes,
            "price": str(s.price), "is_active": s.is_active}


@router.get("/services")
def services(actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    return [_service_row(s) for s in db.scalars(select(Service).order_by(Service.category, Service.name))]


@router.post("/services", status_code=201)
def create_service(payload: ServiceIn, actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    service = Service(**payload.model_dump())
    db.add(service)
    audit(db, actor, "service.create", payload.name, payload.model_dump())
    _save(db, "A service with that name already exists")
    return _service_row(service)


@router.put("/services/{service_id}")
def update_service(service_id: UUID, payload: ServiceIn, actor: str = Depends(require_admin),
                   db: Session = Depends(get_db)):
    service = _get(db, Service, service_id, "Service")
    # Booked appointments keep the price and duration they were booked with.
    for key, value in payload.model_dump().items():
        setattr(service, key, value)
    audit(db, actor, "service.update", service_id, payload.model_dump())
    _save(db, "A service with that name already exists")
    return _service_row(service)


# ---- Stylists, skills, hours and leave

class StylistIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=20)
    is_active: bool = True

    def columns(self) -> dict:
        # Blank means none; two blank emails must not count as duplicates.
        return {k: (None if v == "" else v) for k, v in self.model_dump().items()}


class Skills(BaseModel):
    service_ids: list[UUID] = Field(max_length=200)


class Shift(BaseModel):
    day_of_week: int = Field(ge=1, le=7)
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def ordered(self):
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class Schedule(BaseModel):
    shifts: list[Shift] = Field(max_length=28)


class LeaveIn(BaseModel):
    starts_at: datetime
    ends_at: datetime
    reason: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def ordered(self):
        if not self.starts_at.tzinfo or not self.ends_at.tzinfo:
            raise ValueError("Times must include a timezone offset")
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        return self


def _stylist_row(db: Session, s: Stylist) -> dict:
    now = datetime.now(timezone.utc)
    shifts = db.scalars(select(StaffSchedule).where(
        StaffSchedule.stylist_id == s.id, StaffSchedule.is_working.is_(True)
    ).order_by(StaffSchedule.day_of_week, StaffSchedule.start_time))
    leave = db.scalars(select(StaffLeave).where(
        StaffLeave.stylist_id == s.id, StaffLeave.ends_at > now).order_by(StaffLeave.starts_at))
    return {
        "id": str(s.id), "name": s.name, "email": s.email, "phone": s.phone,
        "is_active": s.is_active,
        "service_ids": [str(x) for x in db.scalars(
            select(StaffService.service_id).where(StaffService.stylist_id == s.id))],
        "shifts": [{"day_of_week": x.day_of_week, "start_time": x.start_time.strftime("%H:%M"),
                    "end_time": x.end_time.strftime("%H:%M")} for x in shifts],
        "leave": [{"id": str(x.id), "starts_at": x.starts_at.isoformat(),
                   "ends_at": x.ends_at.isoformat(), "reason": x.reason} for x in leave],
    }


def _changed(db: Session, stylist: Stylist) -> dict:
    return {"stylist": _stylist_row(db, stylist), "affected_appointments": affected_appointments(db, stylist.id)}


@router.get("/stylists")
def stylists(actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    return [_stylist_row(db, s) for s in db.scalars(select(Stylist).order_by(Stylist.name))]


@router.post("/stylists", status_code=201)
def create_stylist(payload: StylistIn, actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    stylist = Stylist(**payload.columns())
    db.add(stylist)
    audit(db, actor, "stylist.create", payload.name)
    _save(db, "A stylist with that email already exists")
    return _stylist_row(db, stylist)


@router.put("/stylists/{stylist_id}")
def update_stylist(stylist_id: UUID, payload: StylistIn, actor: str = Depends(require_admin),
                   db: Session = Depends(get_db)):
    stylist = _get(db, Stylist, stylist_id, "Stylist")
    for key, value in payload.columns().items():
        setattr(stylist, key, value)
    audit(db, actor, "stylist.update", stylist_id, payload.model_dump())
    _save(db, "A stylist with that email already exists")
    return _changed(db, stylist)


@router.put("/stylists/{stylist_id}/services")
def set_skills(stylist_id: UUID, payload: Skills, actor: str = Depends(require_admin),
               db: Session = Depends(get_db)):
    stylist = _get(db, Stylist, stylist_id, "Stylist")
    db.execute(delete(StaffService).where(StaffService.stylist_id == stylist_id))
    db.add_all(StaffService(stylist_id=stylist_id, service_id=x) for x in set(payload.service_ids))
    audit(db, actor, "stylist.skills", stylist_id, {"service_ids": [str(x) for x in payload.service_ids]})
    _save(db, "One of those services does not exist")
    return _changed(db, stylist)


@router.put("/stylists/{stylist_id}/schedule")
def set_schedule(stylist_id: UUID, payload: Schedule, actor: str = Depends(require_admin),
                 db: Session = Depends(get_db)):
    stylist = _get(db, Stylist, stylist_id, "Stylist")
    ordered = sorted(payload.shifts, key=lambda x: (x.day_of_week, x.start_time))
    for a, b in zip(ordered, ordered[1:]):
        if a.day_of_week == b.day_of_week and b.start_time < a.end_time:
            raise HTTPException(422, "Shifts on the same day must not overlap")
    db.execute(delete(StaffSchedule).where(StaffSchedule.stylist_id == stylist_id))
    db.add_all(StaffSchedule(stylist_id=stylist_id, **shift.model_dump()) for shift in ordered)
    audit(db, actor, "stylist.schedule", stylist_id, payload.model_dump(mode="json"))
    db.commit()
    return _changed(db, stylist)


@router.post("/stylists/{stylist_id}/leave", status_code=201)
def add_leave(stylist_id: UUID, payload: LeaveIn, actor: str = Depends(require_admin),
              db: Session = Depends(get_db)):
    stylist = _get(db, Stylist, stylist_id, "Stylist")
    db.add(StaffLeave(stylist_id=stylist_id, **payload.model_dump()))
    audit(db, actor, "leave.create", stylist_id, payload.model_dump(mode="json"))
    db.commit()
    return _changed(db, stylist)


@router.delete("/leave/{leave_id}")
def remove_leave(leave_id: UUID, actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    leave = _get(db, StaffLeave, leave_id, "Leave")
    audit(db, actor, "leave.delete", leave.stylist_id)
    db.delete(leave)
    db.commit()
    return {"ok": True}


# ---- Holidays

class HolidayIn(BaseModel):
    day: date
    name: str = Field(min_length=2, max_length=120)


@router.get("/holidays")
def holidays(actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    today = datetime.now(get_timezone(db)).date()
    return [{"day": h.day.isoformat(), "name": h.name} for h in db.scalars(
        select(SalonHoliday).where(SalonHoliday.day >= today).order_by(SalonHoliday.day))]


@router.post("/holidays", status_code=201)
def add_holiday(payload: HolidayIn, actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    db.merge(SalonHoliday(salon_id=db.info["salon_id"], day=payload.day, name=payload.name))
    audit(db, actor, "holiday.create", payload.day, {"name": payload.name})
    db.commit()
    return {"affected_appointments": affected_appointments(db)}


@router.delete("/holidays/{day}")
def remove_holiday(day: date, actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    db.delete(_get(db, SalonHoliday, (db.info["salon_id"], day), "Holiday"))
    audit(db, actor, "holiday.delete", day)
    db.commit()
    return {"ok": True}


# ---- Appointments

def _appointment_row(db: Session, a: Appointment) -> dict:
    customer = db.get(Customer, a.customer_id)
    return {**describe_appointment(db, a), "id": str(a.id), "customer_id": str(customer.id),
            "customer_name": customer.name, "customer_phone": customer.phone}


def _range(db: Session, start: date, end: date) -> tuple[datetime, datetime]:
    if end < start or (end - start).days > 366:
        raise HTTPException(422, "Choose a range of up to one year")
    tz = get_timezone(db)
    return (datetime.combine(start, time.min, tz), datetime.combine(end + timedelta(days=1), time.min, tz))


@router.get("/appointments")
def appointments(start: date = Query(alias="from"), end: date = Query(alias="to"),
                 actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    first, after = _range(db, start, end)
    rows = db.scalars(select(Appointment).where(
        Appointment.start_at >= first, Appointment.start_at < after
    ).order_by(Appointment.start_at).limit(500))
    return [_appointment_row(db, a) for a in rows]


@router.get("/conflicts")
def conflicts(actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    return affected_appointments(db)


class StatusIn(BaseModel):
    status: str = Field(pattern="^(COMPLETED|NO_SHOW|CANCELLED)$")
    reason: str | None = Field(default=None, max_length=500)


@router.post("/appointments/{appointment_id}/status")
def set_status(appointment_id: UUID, payload: StatusIn, actor: str = Depends(require_admin),
               db: Session = Depends(get_db)):
    # Saved by the same commit as the change, and dropped with it on any error.
    audit(db, actor, f"appointment.{payload.status.lower()}", appointment_id)
    if payload.status == "CANCELLED":
        try:
            appointment = cancel_appointment(db, appointment_id, payload.reason, by_salon=True)
        except DomainError as exc:
            raise HTTPException(exc.status_code, exc.detail)
    else:
        appointment = db.scalar(select(Appointment).where(Appointment.id == appointment_id).with_for_update())
        if not appointment:
            raise HTTPException(404, "Appointment not found")
        # Either outcome can be corrected to the other; a cancelled booking stays cancelled.
        if appointment.status == "CANCELLED":
            raise HTTPException(409, "This appointment was cancelled")
        if appointment.start_at > datetime.now(timezone.utc):
            raise HTTPException(409, "This appointment has not started yet")
        appointment.status = payload.status
        appointment.updated_at = datetime.now(timezone.utc)
    db.commit()
    return _appointment_row(db, appointment)


# ---- Customers

def _customer_row(c: Customer) -> dict:
    return {"id": str(c.id), "name": c.name, "phone": c.phone, "email": c.email}


@router.get("/customers")
def customers(q: str = Query(default="", max_length=100), actor: str = Depends(require_admin),
              db: Session = Depends(get_db)):
    query = select(Customer).where(Customer.phone.not_like("del-%"))
    if q.strip():
        term = q.strip().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        query = query.where(or_(*(column.ilike(f"%{term}%") for column in
                                  (Customer.name, Customer.phone, Customer.email))))
    return [_customer_row(c) for c in db.scalars(query.order_by(Customer.name).limit(50))]


@router.get("/customers/{customer_id}")
def customer(customer_id: UUID, actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    row = _get(db, Customer, customer_id, "Customer")
    history = db.scalars(select(Appointment).where(Appointment.customer_id == customer_id)
                         .order_by(Appointment.start_at.desc()).limit(100))
    preferences = []
    for p in db.scalars(select(CustomerProfile).where(CustomerProfile.customer_id == customer_id)):
        stylist = db.get(Stylist, p.preferred_stylist_id) if p.preferred_stylist_id else None
        preferences.append({"email": p.email, "preferred_stylist": stylist.name if stylist else None,
                            "notes": p.notes, "marketing_consent": p.marketing_consent})
    return {**_customer_row(row), "staff_notes": row.staff_notes, "preferences": preferences,
            "appointments": [_appointment_row(db, a) for a in history]}


class NotesIn(BaseModel):
    staff_notes: str | None = Field(default=None, max_length=1000)


@router.put("/customers/{customer_id}/notes")
def set_notes(customer_id: UUID, payload: NotesIn, actor: str = Depends(require_admin),
              db: Session = Depends(get_db)):
    _get(db, Customer, customer_id, "Customer").staff_notes = payload.staff_notes
    audit(db, actor, "customer.notes", customer_id)
    db.commit()
    return {"ok": True}


class MergeIn(BaseModel):
    source_id: UUID


@router.post("/customers/{customer_id}/merge")
def merge_customers(customer_id: UUID, payload: MergeIn, actor: str = Depends(require_admin),
                    db: Session = Depends(get_db)):
    """Move everything from the duplicate (source) into this record, then remove the duplicate."""
    if payload.source_id == customer_id:
        raise HTTPException(422, "Choose two different customers")
    target = _get(db, Customer, customer_id, "Customer")
    source = _get(db, Customer, payload.source_id, "Customer")
    db.execute(update(Appointment).where(Appointment.customer_id == source.id).values(customer_id=target.id))
    for profile in list(db.scalars(select(CustomerProfile).where(CustomerProfile.customer_id == source.id))):
        if not db.get(CustomerProfile, (target.id, profile.email)):
            db.add(CustomerProfile(
                customer_id=target.id, email=profile.email, preferred_stylist_id=profile.preferred_stylist_id,
                notes=profile.notes, marketing_consent=profile.marketing_consent, consent_at=profile.consent_at))
        db.delete(profile)
    target.email = target.email or source.email
    target.staff_notes = "\n".join(x for x in (target.staff_notes, source.staff_notes) if x) or None
    audit(db, actor, "customer.merge", customer_id, {"source_id": str(source.id)})
    db.flush()
    db.delete(source)
    db.commit()
    return _customer_row(target)


# ---- Reports

def _overlap_minutes(a_start, a_end, b_start, b_end) -> float:
    return max(0.0, (min(a_end, b_end) - max(a_start, b_start)).total_seconds() / 60)


@router.get("/reports")
def reports(start: date = Query(alias="from"), end: date = Query(alias="to"),
            actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    first, after = _range(db, start, end)
    tz = get_timezone(db)
    rows = list(db.scalars(select(Appointment).where(
        Appointment.start_at >= first, Appointment.start_at < after)))
    by_status = {s: 0 for s in ("CONFIRMED", "COMPLETED", "NO_SHOW", "CANCELLED", "PENDING")}
    for a in rows:
        by_status[a.status] += 1

    def total(*statuses):
        return float(sum(a.total_amount for a in rows if a.status in statuses))

    closed = set(db.scalars(select(SalonHoliday.day).where(SalonHoliday.day.between(start, end))))
    days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    utilisation = []
    for stylist in db.scalars(select(Stylist).where(Stylist.is_active.is_(True)).order_by(Stylist.name)):
        shifts = list(db.scalars(select(StaffSchedule).where(
            StaffSchedule.stylist_id == stylist.id, StaffSchedule.is_working.is_(True))))
        leave = list(db.scalars(select(StaffLeave).where(
            StaffLeave.stylist_id == stylist.id, StaffLeave.starts_at < after, StaffLeave.ends_at > first)))
        available = 0.0
        for day in days:
            if day in closed:
                continue
            for shift in (s for s in shifts if s.day_of_week == day.isoweekday()):
                opens = datetime.combine(day, shift.start_time, tz)
                closes = datetime.combine(day, shift.end_time, tz)
                away = sum(_overlap_minutes(opens, closes, x.starts_at, x.ends_at) for x in leave)
                available += max(0.0, (closes - opens).total_seconds() / 60 - away)
        booked = sum((a.end_at - a.start_at).total_seconds() / 60 for a in rows
                     if a.stylist_id == stylist.id and a.status != "CANCELLED")
        utilisation.append({"stylist": stylist.name, "booked_minutes": round(booked),
                            "available_minutes": round(available),
                            "percent": round(100 * booked / available, 1) if available else None})
    kept = [a for a in rows if a.status not in ("CANCELLED", "NO_SHOW")]
    by_hour: dict[int, int] = {}
    by_day = {day: 0.0 for day in days}
    for a in kept:
        local = a.start_at.astimezone(tz)
        by_hour[local.hour] = by_hour.get(local.hour, 0) + 1
        by_day[local.date()] += float(a.total_amount)
    return {
        "clients_total": db.scalar(select(func.count()).select_from(Customer).where(Customer.phone.not_like("del-%"))),
        "active_services": db.scalar(select(func.count()).select_from(Service).where(Service.is_active.is_(True))),
        "active_stylists": len(utilisation),
        "by_hour": [{"hour": hour, "count": by_hour[hour]} for hour in sorted(by_hour)],
        "by_day": [{"day": day.isoformat(), "revenue": value} for day, value in by_day.items()],
        "from": start.isoformat(), "to": end.isoformat(), "bookings": len(rows), "by_status": by_status,
        "revenue_completed": total("COMPLETED"), "revenue_expected": total("CONFIRMED", "PENDING"),
        "cancellation_percent": round(100 * by_status["CANCELLED"] / len(rows), 1) if rows else 0,
        "utilisation": utilisation,
    }


@router.get("/audit")
def audit_log(actor: str = Depends(require_admin), db: Session = Depends(get_db)):
    return [{"at": r.created_at.isoformat(), "actor": r.actor, "action": r.action,
             "target": r.target, "details": r.details}
            for r in db.scalars(select(AdminAudit).order_by(AdminAudit.created_at.desc()).limit(200))]
