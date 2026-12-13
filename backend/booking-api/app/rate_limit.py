"""Sliding-window rate limiter shared by all replicas through Redis."""
from __future__ import annotations

import logging
import time
from uuid import uuid4

logger = logging.getLogger("salon.rate_limit")

# Runs atomically inside Redis and uses the Redis clock, so replicas with
# differing clocks still agree. Returns {allowed, retry_after_ms}.
_SCRIPT = """
local key, window, limit = KEYS[1], tonumber(ARGV[1]), tonumber(ARGV[2])
local t = redis.call('TIME')
local now = t[1] * 1000 + math.floor(t[2] / 1000)
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
if redis.call('ZCARD', key) >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  return {0, tonumber(oldest[2]) + window - now}
end
redis.call('ZADD', key, now, ARGV[3])
redis.call('PEXPIRE', key, window)
return {1, 0}
"""


class RedisRateLimiter:
    def __init__(self, url: str, prefix: str, *, timeout: float = 0.25, cooldown: float = 5.0):
        from redis.asyncio import Redis
        from redis.asyncio.retry import Retry
        from redis.backoff import NoBackoff

        self._redis = Redis.from_url(
            url, socket_timeout=timeout, socket_connect_timeout=timeout,
            retry=Retry(NoBackoff(), 0),
        )
        self._script = self._redis.register_script(_SCRIPT)
        self._prefix = prefix
        self._cooldown = cooldown
        self._skip_until = 0.0

    async def allow(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int] | None:
        """Return (allowed, retry_after_seconds), or None if Redis is unavailable."""
        if time.monotonic() < self._skip_until:
            return None
        try:
            allowed, retry_ms = await self._script(
                keys=[f"ratelimit:{self._prefix}:{key}"],
                args=[window_seconds * 1000, limit, uuid4().hex],
            )
        except Exception as exc:
            # Do not make every request wait for a timeout while Redis is down.
            self._skip_until = time.monotonic() + self._cooldown
            logger.warning("Redis rate limiter unavailable, limiting per process: %s", type(exc).__name__)
            return None
        return bool(allowed), 0 if allowed else max(1, (int(retry_ms) + 999) // 1000)
