"""Request protection and structured observability middleware.

The in-process limiter is suitable for a single-replica POC. Use a shared Redis
limiter before running multiple API replicas. Set redis_url to share limits
through Redis; without it, or while Redis is down, counting is per process.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections import deque
from datetime import datetime, timezone
from threading import Lock
from uuid import uuid4

from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .rate_limit import RedisRateLimiter


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in ("correlation_id", "method", "path", "status_code", "duration_ms", "client_ip", "error_code"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, separators=(",", ":"), default=str)


def configure_json_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(getattr(logging, level.upper(), logging.INFO))


class RequestProtectionMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, default_limit: int = 60, default_window: int = 60,
                 mutation_limit: int = 20, chat_limit: int = 15,
                 max_body_bytes: int = 1_048_576, redis_url: str | None = None,
                 redis_prefix: str = "booking-api",
                 service_key: str | None = None, salon_limit=None):
        super().__init__(app)
        self.service_key = service_key
        # salon_limit(salon_id) -> that salon's own limit for changes, or None.
        self.salon_limit = salon_limit
        self._salon_limits: dict[str, tuple[float, int | None]] = {}
        self.default_limit = max(1, default_limit)
        self.default_window = max(1, default_window)
        self.mutation_limit = max(1, mutation_limit)
        self.chat_limit = max(1, chat_limit)
        self.max_body_bytes = max(1024, max_body_bytes)
        self._hits: dict[str, deque[float]] = {}
        self._lock = Lock()
        self._logger = logging.getLogger("salon.http")
        self._shared = RedisRateLimiter(redis_url, redis_prefix) if redis_url else None

    async def _check(self, key: str, limit: int) -> tuple[bool, int]:
        if self._shared:
            result = await self._shared.allow(key, limit, self.default_window)
            if result is not None:
                return result
        return self._allow(key, time.monotonic(), limit)

    def _limit_for(self, request: Request) -> tuple[str, int]:
        path = request.url.path
        if path.startswith("/health/") or request.method == "OPTIONS":
            return "exempt", 0
        if path == "/chat":
            return "chat", self.chat_limit
        if request.method in {"POST", "PATCH", "PUT", "DELETE"}:
            return "mutation", self.mutation_limit
        return "default", self.default_limit

    async def _for_salon(self, request: Request, scope: str, limit: int) -> tuple[str, int]:
        """Only our own services are believed about which salon they act for."""
        salon = request.headers.get("x-salon-id", "")
        key = request.headers.get("x-api-key", "")
        if not (self.service_key and key == self.service_key and re.fullmatch(r"[0-9a-fA-F-]{36}", salon)):
            return "", limit
        if scope == "mutation" and self.salon_limit:
            expires, own = self._salon_limits.get(salon, (0.0, None))
            if expires <= time.monotonic():
                own = await run_in_threadpool(self.salon_limit, salon)
                self._salon_limits[salon] = (time.monotonic() + 30, own)
            limit = own or limit
        return f":{salon.lower()}", limit

    def _allow(self, key: str, now: float, limit: int) -> tuple[bool, int]:
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            cutoff = now - self.default_window
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry = max(1, int(bucket[0] + self.default_window - now + 0.999))
                return False, retry
            bucket.append(now)
            # Bound memory if clients rotate source addresses/keys.
            if len(self._hits) > 10_000:
                stale_before = now - self.default_window
                for old_key in list(self._hits)[:2_000]:
                    old = self._hits[old_key]
                    while old and old[0] <= stale_before:
                        old.popleft()
                    if not old:
                        self._hits.pop(old_key, None)
            return True, 0

    async def dispatch(self, request: Request, call_next) -> Response:
        raw_id = request.headers.get("X-Correlation-ID", "")
        correlation_id = raw_id if re.fullmatch(r"[A-Za-z0-9._:-]{1,100}", raw_id) else str(uuid4())
        request.state.correlation_id = correlation_id
        started = time.perf_counter()
        path = request.url.path
        client_ip = request.client.host if request.client else "unknown"

        try:
            content_length = request.headers.get("content-length")
            try:
                declared_length = int(content_length) if content_length is not None else 0
            except ValueError:
                response = JSONResponse({"detail": "Invalid Content-Length", "error_code": "INVALID_CONTENT_LENGTH", "correlation_id": correlation_id}, status_code=400)
                declared_length = 0
            if content_length is not None and declared_length < 0:
                response = JSONResponse({"detail": "Invalid Content-Length", "error_code": "INVALID_CONTENT_LENGTH", "correlation_id": correlation_id}, status_code=400)
            elif declared_length > self.max_body_bytes:
                response = JSONResponse({"detail": "Request body too large", "error_code": "REQUEST_TOO_LARGE", "correlation_id": correlation_id}, status_code=413)
            elif not (content_length is not None and (not content_length.isdigit() or declared_length < 0)):
                scope, limit = self._limit_for(request)
                if scope != "exempt":
                    # Never trust X-Forwarded-For here. Configure trusted-proxy handling explicitly at the edge.
                    api_key = request.headers.get("x-api-key", "")
                    principal = hashlib.sha256(api_key.encode()).hexdigest()[:16] if api_key else client_ip
                    salon, limit = await self._for_salon(request, scope, limit)
                    allowed, retry_after = await self._check(f"{scope}:{principal}:{client_ip}{salon}", limit)
                    if not allowed:
                        response = JSONResponse(
                            {"detail": "Rate limit exceeded. Please retry later.", "error_code": "RATE_LIMIT_EXCEEDED", "retryable": True, "correlation_id": correlation_id},
                            status_code=429,
                            headers={"Retry-After": str(retry_after)},
                        )
                    else:
                        response = await call_next(request)
                else:
                    response = await call_next(request)
        except Exception:
            self._logger.exception("request_processing_failed", extra={"correlation_id": correlation_id, "method": request.method, "path": path})
            response = JSONResponse({"detail": "Internal server error", "error_code": "INTERNAL_ERROR", "correlation_id": correlation_id}, status_code=500)

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers["X-Correlation-ID"] = correlation_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        self._logger.info(
            "http_request",
            extra={"correlation_id": correlation_id, "method": request.method, "path": path,
                   "status_code": response.status_code, "duration_ms": duration_ms, "client_ip": client_ip},
        )
        return response
