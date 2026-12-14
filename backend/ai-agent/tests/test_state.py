import asyncio

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app import main
from app.agent import AgentDependencyError, close_interrupted_tool_calls
from app.state import ThreadBusyError, thread_lock

SALON = "00000000-0000-0000-0000-000000000001"


def ai_with_calls(*ids):
    return AIMessage(content="", tool_calls=[{"id": i, "name": "confirm_booking", "args": {}} for i in ids])


def test_unanswered_tool_calls_are_closed_as_unknown():
    history = [HumanMessage("book"), ai_with_calls("a", "b"),
               ToolMessage(content="ok", tool_call_id="a")]
    repairs = close_interrupted_tool_calls(history)
    assert [r.tool_call_id for r in repairs] == ["b"]
    assert "outcome_unknown=true" in repairs[0].content


def test_complete_history_needs_no_repair():
    history = [HumanMessage("book"), ai_with_calls("a"), ToolMessage(content="ok", tool_call_id="a")]
    assert close_interrupted_tool_calls(history) == []
    assert close_interrupted_tool_calls([]) == []


def test_thread_lock_rejects_second_turn_and_releases():
    async def scenario():
        async with thread_lock("salon-thread-lock"):
            with pytest.raises(ThreadBusyError):
                async with thread_lock("salon-thread-lock"):
                    pass
            async with thread_lock("salon-thread-other"):
                pass
        async with thread_lock("salon-thread-lock"):
            pass

    asyncio.run(scenario())


@pytest.mark.parametrize("error, status, outcome_unknown", [
    (ThreadBusyError("t"), 409, False),
    (AgentDependencyError("state lost", outcome_unknown=True), 503, True),
])
def test_chat_maps_state_errors(monkeypatch, error, status, outcome_unknown):
    async def fail(**kwargs):
        raise error

    monkeypatch.setattr(main, "run_agent", fail)
    response = TestClient(main.app).post(
        "/chat",
        headers={"X-API-Key": main.settings.api_key},
        json={"salon_id": SALON, "thread_id": "salon-thread-006", "message": "Confirm", "confirm_action": True},
    )
    assert response.status_code == status
    assert response.json()["outcome_unknown"] is outcome_unknown
    assert response.json()["retryable"] is (not outcome_unknown)
