import asyncio

import httpx
import pytest

from app import api_client as module
from app.api_client import BookingApiClient


class FakeAsyncClient:
    def __init__(self, *, timeout, handler):
        self.timeout = timeout
        self.handler = handler

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def request(self, method, url, **kwargs):
        return await self.handler(method, url, **kwargs)


def make_response(status_code, json_body=None, headers=None):
    request = httpx.Request("GET", "http://booking-api.test/services")
    return httpx.Response(status_code, json=json_body, headers=headers, request=request)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def sleep(_delay):
        return None
    monkeypatch.setattr(module.asyncio, "sleep", sleep)


@pytest.mark.asyncio
async def test_get_retries_transient_503_then_succeeds(monkeypatch):
    calls = 0

    async def handler(method, url, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return make_response(503, {"detail": "temporarily unavailable"})
        return make_response(200, [{"id": "service-1"}])

    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kw: FakeAsyncClient(handler=handler, **kw))
    client = BookingApiClient()
    result = await client.request("GET", "/services")

    assert calls == 2
    assert result["ok"] is True
    assert result["data"] == [{"id": "service-1"}]
    assert result["request_id"]


@pytest.mark.asyncio
async def test_get_returns_structured_error_after_retry_limit(monkeypatch):
    calls = 0

    async def handler(method, url, **kwargs):
        nonlocal calls
        calls += 1
        return make_response(503, {"detail": "maintenance"})

    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kw: FakeAsyncClient(handler=handler, **kw))
    client = BookingApiClient()
    result = await client.request("GET", "/services")

    assert calls == client.max_get_retries + 1
    assert result["ok"] is False
    assert result["status_code"] == 503
    assert result["retryable"] is True
    assert result["outcome_unknown"] is False


@pytest.mark.asyncio
async def test_mutation_is_not_retried_and_marks_outcome_unknown(monkeypatch):
    calls = 0

    async def handler(method, url, **kwargs):
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("response timed out")

    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kw: FakeAsyncClient(handler=handler, **kw))
    client = BookingApiClient()
    result = await client.request("POST", "/appointments", json_body={"idempotency_key": "test-key-123"})

    assert calls == 1
    assert result["ok"] is False
    assert result["status_code"] == 504
    assert result["retryable"] is False
    assert result["outcome_unknown"] is True


@pytest.mark.asyncio
async def test_request_sends_correlation_headers(monkeypatch):
    captured = {}

    async def handler(method, url, **kwargs):
        captured.update(kwargs)
        return make_response(200, {"status": "ok"})

    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kw: FakeAsyncClient(handler=handler, **kw))
    client = BookingApiClient()
    result = await client.request("GET", "/health/ready", authenticated=False)

    assert captured["headers"]["X-Correlation-ID"] == result["request_id"]
    assert captured["headers"]["X-Request-ID"] == result["request_id"]
    assert "X-API-Key" not in captured["headers"]
