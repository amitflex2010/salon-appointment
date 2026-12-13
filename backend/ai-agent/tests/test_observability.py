from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.observability import RequestProtectionMiddleware


def make_client():
    app = FastAPI()
    app.add_middleware(RequestProtectionMiddleware, default_limit=2, default_window=60,
                       mutation_limit=2, chat_limit=2, max_body_bytes=1024)

    @app.get("/services")
    def services():
        return {"ok": True}

    @app.get("/health/live")
    def health():
        return {"status": "ok"}

    @app.post("/appointments")
    def create():
        return {"created": True}

    return TestClient(app)


def test_correlation_id_and_security_headers_are_added():
    client = make_client()
    response = client.get("/services", headers={"X-Correlation-ID": "phase4-test-001"})
    assert response.status_code == 200
    assert response.headers["X-Correlation-ID"] == "phase4-test-001"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"


def test_rate_limit_returns_429_and_retry_after():
    client = make_client()
    assert client.get("/services").status_code == 200
    assert client.get("/services").status_code == 200
    response = client.get("/services")
    assert response.status_code == 429
    assert response.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
    assert int(response.headers["Retry-After"]) >= 1


def test_health_endpoint_is_exempt_from_rate_limit():
    client = make_client()
    assert [client.get("/health/live").status_code for _ in range(5)] == [200] * 5


def test_oversized_request_is_rejected():
    client = make_client()
    response = client.post("/appointments", content=b"x" * 2048,
                           headers={"Content-Length": "2048"})
    assert response.status_code == 413
    assert response.json()["error_code"] == "REQUEST_TOO_LARGE"
