import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from langchain_core.messages import ToolMessage

from app.agent import build_system_prompt, find_pending_action, select_tools

ALL = ["list_services", "get_appointment", "book_appointment", "find_my_appointment",
       "prepare_booking", "confirm_booking", "confirm_appointment_change"]


def test_the_model_can_prepare_but_never_confirm_or_decline():
    offered = {t.name for t in select_tools([SimpleNamespace(name=n) for n in ALL + ["reject_booking"]])}
    assert offered == {"list_services", "find_my_appointment", "prepare_booking"}


def tool_message(name, body):
    return ToolMessage(content=json.dumps(body), name=name, tool_call_id="c")


def prepared(minutes=5):
    expires = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()
    return tool_message("prepare_booking", {"ok": True, "data": {
        "action_id": "a1", "confirmation_token": "secret", "expires_at": expires, "summary": {"x": 1}}})


def test_pending_action_is_reported_without_the_token():
    pending = find_pending_action([prepared()])
    assert pending["action_type"] == "BOOK" and pending["summary"] == {"x": 1}
    assert "secret" not in json.dumps(pending)


def test_pending_action_clears_when_done_or_expired():
    assert find_pending_action([prepared(), tool_message("confirm_booking", {"ok": True})]) is None
    assert find_pending_action([prepared(), tool_message("confirm_booking", {"ok": False, "status_code": 410})]) is None
    assert find_pending_action([prepared(minutes=-1)]) is None
    # A failure that leaves the action usable keeps it.
    assert find_pending_action([prepared(), tool_message("confirm_booking", {"ok": False, "status_code": 503})])


def test_prompt_has_weekday_calendar():
    prompt = build_system_prompt("salon-thread-007")
    assert "CALENDAR" in prompt and "Monday " in prompt


def test_prompt_and_dates_follow_the_salon():
    from app import salon
    from app.decisions import when

    token = salon.current.set(salon.Salon(id="s", name="Glow Salon", timezone="Europe/London", currency="GBP"))
    try:
        prompt = build_system_prompt("web-thread")
        assert "Glow Salon" in prompt and "TIMEZONE: Europe/London" in prompt and "GBP" in prompt
        assert "Asia/Kolkata" not in prompt
        # London is on summer time in June and not in December.
        assert when("2026-06-01T10:00:00+00:00").endswith("11:00 AM")
        assert when("2026-12-01T10:00:00+00:00").endswith("10:00 AM")
    finally:
        salon.current.reset(token)
