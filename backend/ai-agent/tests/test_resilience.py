import asyncio

import pytest
from fastapi.testclient import TestClient

from app import main

SALON = "00000000-0000-0000-0000-000000000001"
from app.agent import AgentDependencyError, AgentExecutionTimeout, AgentReply


@pytest.fixture
def client():
    return TestClient(main.app)


def test_chat_returns_503_for_dependency_failure(client, monkeypatch):
    async def fail(**kwargs):
        raise AgentDependencyError("private dependency detail")

    monkeypatch.setattr(main, "run_agent", fail)
    response = client.post(
        "/chat",
        headers={"X-API-Key": main.settings.api_key, "X-Correlation-ID": "test-correlation-123"},
        json={"salon_id": SALON, "thread_id": "salon-thread-001", "message": "Show services"},
    )
    assert response.status_code == 503
    assert response.json()["error_code"] == "AGENT_DEPENDENCY_UNAVAILABLE"
    assert response.json()["retryable"] is True
    assert response.headers["X-Correlation-ID"] == "test-correlation-123"
    assert "private dependency detail" not in response.text


def test_chat_returns_504_and_unknown_outcome_for_confirmation_timeout(client, monkeypatch):
    async def fail(**kwargs):
        raise AgentExecutionTimeout("private timeout detail")

    monkeypatch.setattr(main, "run_agent", fail)
    response = client.post(
        "/chat",
        headers={"X-API-Key": main.settings.api_key},
        json={"salon_id": SALON, "thread_id": "salon-thread-002", "message": "Confirm it", "confirm_action": True},
    )
    assert response.status_code == 504
    assert response.json()["error_code"] == "AGENT_TIMEOUT"
    assert response.json()["outcome_unknown"] is True
    assert response.headers.get("X-Correlation-ID")


def test_chat_returns_success_and_correlation_id(client, monkeypatch):
    async def succeed(**kwargs):
        assert kwargs["correlation_id"]
        return AgentReply("Here are the available services.")

    monkeypatch.setattr(main, "run_agent", succeed)
    response = client.post(
        "/chat",
        headers={"X-API-Key": main.settings.api_key},
        json={"salon_id": SALON, "thread_id": "salon-thread-003", "message": "Show services"},
    )
    assert response.status_code == 200
    assert response.json()["response"] == "Here are the available services."
    assert response.json()["correlation_id"] == response.headers["X-Correlation-ID"]


def test_invalid_correlation_id_is_replaced(client, monkeypatch):
    async def succeed(**kwargs):
        return AgentReply("Ready.")

    monkeypatch.setattr(main, "run_agent", succeed)
    response = client.post(
        "/chat",
        headers={"X-API-Key": main.settings.api_key, "X-Correlation-ID": "bad id\r\n"},
        json={"salon_id": SALON, "thread_id": "salon-thread-004", "message": "Hello"},
    )
    assert response.status_code == 200
    assert response.headers["X-Correlation-ID"] != "bad id\r\n"


def test_system_prompt_has_no_replay_rule():
    from app.agent import build_system_prompt
    prompt = build_system_prompt("salon-thread-005")
    assert "DO NOT repeat that mutation" in prompt
    assert "Never claim a booking" in prompt
