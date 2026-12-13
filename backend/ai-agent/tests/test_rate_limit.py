import asyncio
import os
from uuid import uuid4

import pytest

from app.rate_limit import RedisRateLimiter


def test_unreachable_redis_reports_unavailable():
    async def scenario():
        limiter = RedisRateLimiter("redis://127.0.0.1:1/0", "test")
        assert await limiter.allow("k", 1, 60) is None
        assert await limiter.allow("k", 1, 60) is None  # cooling down

    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="set TEST_REDIS_URL to run")
def test_limit_is_shared_between_instances():
    async def scenario():
        url, key = os.environ["TEST_REDIS_URL"], uuid4().hex
        first, second = RedisRateLimiter(url, "test"), RedisRateLimiter(url, "test")
        assert await first.allow(key, 2, 60) == (True, 0)
        assert await second.allow(key, 2, 60) == (True, 0)
        allowed, retry_after = await first.allow(key, 2, 60)
        assert not allowed and 1 <= retry_after <= 60

    asyncio.run(scenario())
