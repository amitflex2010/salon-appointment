from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import main
from app.agent import AgentReply
from app.salon import Salon, SalonNotFound
from app.web_session import issue_session, read_session

SALON = uuid4()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.settings, "web_chat_enabled", True)

    async def fetch(salon_id):
        if salon_id != SALON:
            raise SalonNotFound
        return Salon(id=str(salon_id), openai_api_key="sk-test")

    monkeypatch.setattr(main, "fetch_salon", fetch)
    return TestClient(main.app)


def test_session_is_signed_and_expires():
    token = issue_session(SALON, now=1000)
    salon, thread = read_session(token, now=1001)
    assert salon == SALON and thread.startswith(f"web-{SALON.hex}-")
    assert read_session(token, now=10**10) is None
    session_id, _, expires, signature = token.split(".")
    # Neither the conversation nor the salon can be swapped.
    assert read_session(f"{'0' * len(session_id)}.{SALON.hex}.{expires}.{signature}", now=1001) is None
    assert read_session(f"{session_id}.{uuid4().hex}.{expires}.{signature}", now=1001) is None
    assert read_session("junk", now=1001) is None
    assert read_session("a.b.é", now=1001) is None


def test_web_chat_uses_the_session_salon_and_conversation(client, monkeypatch):
    seen = {}

    async def run(**kwargs):
        seen.update(kwargs)
        return AgentReply("hi")

    monkeypatch.setattr(main, "run_agent", run)
    token = client.post("/web/session", json={"salon_id": str(SALON)}).json()["session"]
    response = client.post("/web/chat", json={"session": token, "message": "hello",
                                              "thread_id": "someone-else", "salon_id": str(uuid4())})
    assert response.status_code == 200
    assert seen["thread_id"] == read_session(token)[1] and seen["salon"].id == str(SALON)
    assert client.post("/web/chat", json={"session": "x" * 40, "message": "hello"}).status_code == 401


def test_web_chat_refuses_salons_it_cannot_serve(client, monkeypatch):
    assert client.post("/web/session", json={"salon_id": str(uuid4())}).status_code == 404

    async def without_key(salon_id):
        return Salon(id=str(salon_id))

    monkeypatch.setattr(main, "fetch_salon", without_key)
    assert client.post("/web/session", json={"salon_id": str(SALON)}).status_code == 409


def test_one_salons_chat_limit_does_not_affect_another(client, monkeypatch):
    async def run(**kwargs):
        return AgentReply("hi")

    async def fetch(salon_id):
        return Salon(id=str(salon_id), openai_api_key="sk-test", chat_limit_per_minute=1)

    monkeypatch.setattr(main, "run_agent", run)
    monkeypatch.setattr(main, "fetch_salon", fetch)
    say = lambda token: client.post("/web/chat", json={"session": token, "message": "hello"}).status_code
    busy, quiet = (client.post("/web/session", json={"salon_id": str(uuid4())}).json()["session"] for _ in range(2))
    assert [say(busy), say(busy), say(quiet)] == [200, 429, 200]


def test_web_chat_can_be_disabled(client, monkeypatch):
    monkeypatch.setattr(main.settings, "web_chat_enabled", False)
    assert client.post("/web/session", json={"salon_id": str(SALON)}).status_code == 404
