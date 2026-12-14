import asyncio
import logging
import random
import uuid
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from .config import settings

logger = logging.getLogger("salon.mcp.api")

# Only read-only requests are automatically retried. Retrying a mutation after a
# timeout can duplicate a side effect if the API committed before the response was lost.
RETRYABLE_GET_STATUSES = {429, 502, 503, 504}


class BookingApiClient:
    """Resilient service-to-service client for the Booking API."""

    def __init__(self) -> None:
        self.base_url = settings.booking_api_url
        self.timeout = httpx.Timeout(
            connect=min(5.0, settings.request_timeout_seconds),
            read=settings.request_timeout_seconds,
            write=settings.request_timeout_seconds,
            pool=min(5.0, settings.request_timeout_seconds),
        )
        self.headers = {"X-API-Key": settings.booking_api_key}
        self.max_get_retries = settings.max_get_retries

    @staticmethod
    def _retry_after(response: httpx.Response | None, attempt: int) -> float:
        if response is not None:
            value = response.headers.get("Retry-After")
            if value:
                try:
                    return max(0.0, min(float(value), settings.max_retry_backoff_seconds))
                except ValueError:
                    try:
                        retry_at = parsedate_to_datetime(value)
                        if retry_at.tzinfo is None:
                            retry_at = retry_at.replace(tzinfo=timezone.utc)
                        delay = (retry_at - datetime.now(timezone.utc)).total_seconds()
                        return max(0.0, min(delay, settings.max_retry_backoff_seconds))
                    except (TypeError, ValueError, OverflowError):
                        pass

        exponential = settings.retry_backoff_seconds * (2 ** max(0, attempt - 1))
        # Small jitter avoids synchronized retries from multiple MCP workers.
        return min(settings.max_retry_backoff_seconds, exponential) * random.uniform(0.8, 1.2)

    @staticmethod
    def _error_detail(response: httpx.Response) -> str:
        try:
            body = response.json()
            detail = body.get("detail", body) if isinstance(body, dict) else body
        except ValueError:
            detail = response.text
        return str(detail or "Booking API returned an error")[:500]

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: list[tuple[str, str]] | dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        authenticated: bool = True,
        salon_id: str | None = None,
    ) -> dict[str, Any]:
        method = method.upper()
        request_id = str(uuid.uuid4())
        # The key goes with every request for a salon: the API limits each salon separately.
        headers = dict(self.headers) if authenticated or salon_id else {}
        if salon_id:
            headers["X-Salon-ID"] = salon_id
        headers["X-Correlation-ID"] = request_id
        headers["X-Request-ID"] = request_id
        url = f"{self.base_url}{path}"
        retry_allowed = method == "GET"
        max_attempts = 1 + (self.max_get_retries if retry_allowed else 0)

        for attempt in range(1, max_attempts + 1):
            response: httpx.Response | None = None
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.request(
                        method, url, headers=headers, params=params, json=json_body
                    )

                if (
                    retry_allowed
                    and response.status_code in RETRYABLE_GET_STATUSES
                    and attempt < max_attempts
                ):
                    delay = self._retry_after(response, attempt)
                    logger.warning(
                        "Booking API transient response; retrying request_id=%s method=%s path=%s status=%s attempt=%s/%s delay=%.2f",
                        request_id, method, path, response.status_code, attempt, max_attempts, delay,
                    )
                    await asyncio.sleep(delay)
                    continue

                response.raise_for_status()
                if response.status_code == 204 or not response.content:
                    return {"ok": True, "data": None, "request_id": request_id}
                try:
                    data = response.json()
                except ValueError:
                    logger.error("Booking API returned non-JSON response request_id=%s", request_id)
                    return {
                        "ok": False,
                        "status_code": 502,
                        "error_code": "INVALID_UPSTREAM_RESPONSE",
                        "error": "Booking service returned an invalid response.",
                        "retryable": False,
                        "outcome_unknown": False,
                        "request_id": request_id,
                    }
                return {"ok": True, "data": data, "request_id": request_id}

            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code
                detail = self._error_detail(exc.response)
                logger.warning(
                    "Booking API rejected request request_id=%s method=%s path=%s status=%s",
                    request_id, method, path, status_code,
                )
                return {
                    "ok": False,
                    "status_code": status_code,
                    "error_code": "BOOKING_API_REJECTED",
                    "error": detail,
                    "retryable": status_code in RETRYABLE_GET_STATUSES and retry_allowed,
                    "outcome_unknown": False,
                    "request_id": request_id,
                }

            except httpx.TimeoutException:
                if retry_allowed and attempt < max_attempts:
                    delay = self._retry_after(None, attempt)
                    logger.warning(
                        "Booking API GET timed out; retrying request_id=%s path=%s attempt=%s/%s delay=%.2f",
                        request_id, path, attempt, max_attempts, delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                logger.error(
                    "Booking API request timed out request_id=%s method=%s path=%s",
                    request_id, method, path,
                )
                is_mutation = method not in {"GET", "HEAD", "OPTIONS"}
                return {
                    "ok": False,
                    "status_code": 504,
                    "error_code": "BOOKING_API_TIMEOUT",
                    "error": (
                        "Booking service timed out. The operation may have completed; "
                        "check its status before attempting it again."
                        if is_mutation else "Booking service timed out. Please retry shortly."
                    ),
                    "retryable": not is_mutation,
                    "outcome_unknown": is_mutation,
                    "request_id": request_id,
                }

            except httpx.RequestError as exc:
                if retry_allowed and attempt < max_attempts:
                    delay = self._retry_after(None, attempt)
                    logger.warning(
                        "Booking API GET connection error; retrying request_id=%s path=%s attempt=%s/%s delay=%.2f error_type=%s",
                        request_id, path, attempt, max_attempts, delay, type(exc).__name__,
                    )
                    await asyncio.sleep(delay)
                    continue
                logger.error(
                    "Booking API unreachable request_id=%s method=%s path=%s error_type=%s",
                    request_id, method, path, type(exc).__name__,
                )
                is_mutation = method not in {"GET", "HEAD", "OPTIONS"}
                return {
                    "ok": False,
                    "status_code": 503,
                    "error_code": "BOOKING_API_UNAVAILABLE",
                    "error": (
                        "Booking service is unavailable. The operation outcome may be unknown; "
                        "check its status before attempting it again."
                        if is_mutation else "Booking service is temporarily unavailable."
                    ),
                    "retryable": not is_mutation,
                    "outcome_unknown": is_mutation,
                    "request_id": request_id,
                }

        # Defensive fallback; the loop always returns or continues to a final attempt.
        return {
            "ok": False,
            "status_code": 503,
            "error_code": "BOOKING_API_UNAVAILABLE",
            "error": "Booking service is temporarily unavailable.",
            "retryable": True,
            "outcome_unknown": False,
            "request_id": request_id,
        }


booking_api = BookingApiClient()
