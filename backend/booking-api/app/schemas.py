import re
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .phone import normalize_phone


class ServiceOut(BaseModel):
    id: UUID
    name: str
    category: str
    description: str | None
    duration_minutes: int
    buffer_minutes: int
    price: Decimal
    model_config = ConfigDict(from_attributes=True)


class StylistOut(BaseModel):
    id: UUID
    name: str
    email: str | None
    model_config = ConfigDict(from_attributes=True)


class SlotOut(BaseModel):
    stylist_id: UUID
    stylist_name: str
    start_at: datetime
    end_at: datetime
    duration_minutes: int
    total_amount: Decimal


def valid_email(value: str | None) -> str | None:
    """Blank means none. Rejects anything that could add recipients or headers."""
    value = (value or "").strip()
    if not value:
        return None
    if not re.fullmatch(r'[^@\s,;<>"]+@[^@\s,;<>"]+\.[^@\s,;<>"]+', value):
        raise ValueError("customer_email is not a valid email address")
    return value


class AppointmentCreate(BaseModel):
    customer_name: str = Field(min_length=2, max_length=150)
    customer_phone: str = Field(min_length=7, max_length=20)
    customer_email: str | None = Field(default=None, max_length=255)
    service_ids: list[UUID] = Field(min_length=1, max_length=8)
    stylist_id: UUID
    start_at: datetime
    idempotency_key: str = Field(min_length=8, max_length=120)

    _phone = field_validator("customer_phone")(normalize_phone)
    _email = field_validator("customer_email")(valid_email)

    @field_validator("start_at")
    @classmethod
    def require_timezone(cls, value: datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("start_at must include a timezone offset")
        return value


class RescheduleRequest(BaseModel):
    new_start_at: datetime

    @field_validator("new_start_at")
    @classmethod
    def require_timezone(cls, value: datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("new_start_at must include a timezone offset")
        return value


class CancelRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class AppointmentOut(BaseModel):
    id: UUID
    customer_id: UUID
    stylist_id: UUID
    start_at: datetime
    end_at: datetime
    status: str
    total_amount: Decimal
    calendar_event_id: str | None = None
    booking_reference: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class OutboxClaimRequest(BaseModel):
    batch_size: int = Field(default=10, ge=1, le=50)
    lease_seconds: int = Field(default=300, ge=30, le=1800)


class OutboxCompleteRequest(BaseModel):
    calendar_event_id: str | None = Field(default=None, max_length=500)


class OutboxRetryRequest(BaseModel):
    error: str = Field(min_length=1, max_length=2000)


class PendingBookingRequest(BaseModel):
    thread_id: str = Field(min_length=8, max_length=100)
    customer_name: str = Field(min_length=2, max_length=150)
    customer_phone: str = Field(min_length=7, max_length=20)
    _phone = field_validator("customer_phone")(normalize_phone)
    _email = field_validator("customer_email")(valid_email)
    customer_email: str | None = Field(default=None, max_length=255)
    service_ids: list[UUID] = Field(min_length=1, max_length=8)
    stylist_id: UUID
    start_at: datetime

    @field_validator("start_at")
    @classmethod
    def require_timezone(cls, value: datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("start_at must include a timezone offset")
        return value


class PendingActionConfirmation(BaseModel):
    thread_id: str = Field(min_length=8, max_length=100)
    confirmation_token: str = Field(min_length=32, max_length=200)

class AppointmentLookup(BaseModel):
    booking_reference: str = Field(min_length=6, max_length=12)
    customer_phone: str = Field(min_length=7, max_length=20)


class ChangeTarget(BaseModel):
    """Identify an appointment by internal ID, or as a customer would."""
    thread_id: str = Field(min_length=8, max_length=100)
    appointment_id: UUID | None = None
    booking_reference: str | None = Field(default=None, min_length=6, max_length=12)
    customer_phone: str | None = Field(default=None, min_length=7, max_length=20)

    @model_validator(mode="after")
    def one_way_to_identify(self):
        by_customer = bool(self.booking_reference and self.customer_phone)
        if bool(self.appointment_id) == by_customer:
            raise ValueError("Provide appointment_id, or booking_reference with customer_phone")
        return self


class PendingRescheduleRequest(ChangeTarget):
    new_start_at: datetime

    @field_validator("new_start_at")
    @classmethod
    def require_timezone(cls, value: datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("new_start_at must include a timezone offset")
        return value


class PendingCancellationRequest(ChangeTarget):
    reason: str | None = Field(default=None, max_length=500)
