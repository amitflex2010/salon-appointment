"""The salon a conversation belongs to, fetched from the booking API."""
from __future__ import annotations

import time
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx

from .config import settings

# How long a change made by the super admin can take to reach the chat.
CACHE_SECONDS = 30


@dataclass(frozen=True)
class Salon:
    id: str
    name: str = "the salon"
    timezone: str = "Asia/Kolkata"
    currency: str = "INR"
    openai_api_key: str | None = None
    llm_model: str | None = None
    chat_limit_per_minute: int | None = None

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


# The salon of the turn being handled. Each request runs in its own context.
current: ContextVar[Salon] = ContextVar("salon", default=Salon(id=""))


class SalonNotFound(Exception):
    pass


class SalonUnavailable(Exception):
    """The booking API could not be asked."""


_cache: dict[str, tuple[float, Salon]] = {}


async def fetch_salon(salon_id: UUID) -> Salon:
    key = str(salon_id)
    expires, salon = _cache.get(key, (0.0, None))
    if expires > time.monotonic():
        return salon
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(
                f"{settings.booking_api_url}/internal/salons/current/chat",
                headers={"X-API-Key": settings.api_key, "X-Salon-ID": key})
        if response.status_code == 404:
            _cache.pop(key, None)
            raise SalonNotFound(key)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise SalonUnavailable(type(exc).__name__) from exc
    data = response.json()
    salon = Salon(**{name: data[name] for name in Salon.__dataclass_fields__ if data.get(name) is not None})
    _cache[key] = (time.monotonic() + CACHE_SECONDS, salon)
    return salon
