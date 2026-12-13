import pytest
from fastapi.testclient import TestClient

from app import main
from app.agent import AgentReply
from app.web_session import issue_session, thread_for_session


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.settings, "web_chat_enabled", True)
    return TestClient(main.app)


def test_session_is_signed_and_expires():
    token = issue_session(now=1000)
    assert thread_for_session(token, now=1001).startswith("web-")
    assert thread_for_session(token, now=10**10) is None
    head, expires, signature = token.split(".")
    assert thread_for_session(f"{'0' * len(head)}.{expires}.{signature}", now=1001) is None
    assert thread_for_session("junk", now=1001) is None
    assert thread_for_session("a.b.é", now=1001) is None


def test_web_chat_uses_the_session_conversation(client, monkeypatch):
    seen = {}

    async def run(**kwargs):
        seen.update(kwargs)
        return AgentReply("hi")

    monkeypatch.setattr(main, "run_agent", run)
    token = client.post("/web/session").json()["session"]
    response = client.post("/web/chat", json={"session": token, "message": "hello", "thread_id": "someone-else"})
    assert response.status_code == 200
    assert seen["thread_id"] == thread_for_session(token)
    assert client.post("/web/chat", json={"session": "x" * 40, "message": "hello"}).status_code == 401


def test_web_chat_can_be_disabled(client, monkeypatch):
    monkeypatch.setattr(main.settings, "web_chat_enabled", False)
    assert client.post("/web/session").status_code == 404
