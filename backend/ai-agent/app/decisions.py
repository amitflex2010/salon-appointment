"""Everything about changing an appointment that must not depend on the model.

Confirm and Decline run directly from code, and anything the customer is told
about a change (waiting, done, failed) is worded from the backend's result.
"""
from __future__ import annotations

import re
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from .cards import tool_result

PREPARE_TOOLS = {"prepare_booking", "prepare_reschedule", "prepare_cancellation"}
CONFIRM_TOOLS = {"confirm_booking", "confirm_appointment_change"}
REJECT_TOOL = "reject_booking"
SALON_ZONE = ZoneInfo("Asia/Kolkata")

NOTHING_WAITING = "There is nothing waiting for your approval, so I haven't changed anything."
DECLINED = "Okay, I've dropped that request. Nothing has changed."
UNKNOWN = ("I couldn't confirm whether that went through. "
           "Please ask me to check your appointment before trying again.")
NO_CHANGE = "I haven't made any change yet. Tell me what you'd like to book, move or cancel."
REVIEW_WEB = "Please check the details below and press Confirm. Nothing has changed yet."

_CLAIM = re.compile(
    r"successfully|\b(has|have) been (booked|confirmed|cancell?ed|rescheduled|moved)\b"
    r"|\bis (now )?(booked|confirmed|cancell?ed|rescheduled|moved)\b",
    re.IGNORECASE,
)


def _data(message) -> dict:
    data = tool_result(message).get("data")
    return data if isinstance(data, dict) else {}


def _tool_messages(messages: list):
    return (m for m in messages if getattr(m, "type", None) == "tool")


def this_turn(messages: list) -> list:
    for index in range(len(messages) - 1, -1, -1):
        if getattr(messages[index], "type", None) == "human":
            return messages[index:]
    return messages


def find_prepared(messages: list) -> dict | None:
    """The latest prepared action not yet resolved, including its secret token."""
    prepared = None
    for message in _tool_messages(messages):
        result = tool_result(message)
        if message.name in PREPARE_TOOLS and result.get("ok") and _data(message).get("action_id"):
            prepared = _data(message)
        elif message.name in CONFIRM_TOOLS | {REJECT_TOOL}:
            # 409 and 410 mean the action can no longer be executed.
            if result.get("ok") or result.get("status_code") in (409, 410):
                prepared = None
    return prepared


def decision_call(prepared: dict, thread_id: str, approve: bool) -> dict:
    if not approve:
        name = REJECT_TOOL
    elif prepared.get("action_type", "BOOK") == "BOOK":
        name = "confirm_booking"
    else:
        name = "confirm_appointment_change"
    return {
        "name": name,
        "args": {"action_id": prepared["action_id"], "thread_id": thread_id,
                 "confirmation_token": prepared["confirmation_token"]},
        "id": f"call_{uuid4().hex}",
        "type": "tool_call",
    }


def when(value: str | None) -> str:
    if not value:
        return "the requested time"
    return datetime.fromisoformat(value).astimezone(SALON_ZONE).strftime("%A %d %B %Y at %I:%M %p")


def decision_reply(message, approve: bool) -> str:
    """What to tell the customer after Confirm or Decline."""
    result = tool_result(message)
    if result.get("outcome_unknown") or not result:
        return UNKNOWN
    if not result.get("ok"):
        if not approve:
            return "I couldn't drop that request, but it won't happen unless you confirm it."
        if result.get("status_code") in (409, 410):
            return f"That couldn't be done: {result.get('error')} Nothing has changed; please send the request again."
        return "That couldn't be done just now, and nothing has changed. Please try again shortly."
    if not approve:
        return DECLINED
    data = _data(message)
    if message.name == "confirm_booking":
        appointment = data.get("appointment", {})
        return (f"Your appointment is booked for {when(appointment.get('start_at'))}. "
                f"Your booking reference is {appointment.get('booking_reference')}. "
                "Keep it: you need it, with your phone number, to make changes.")
    reference = data.get("booking_reference")
    if data.get("action_type") == "CANCEL":
        return f"Your appointment {reference} is cancelled."
    return f"Your appointment {reference} has moved to {when(data.get('start_at'))}."


def review_text(prepared: dict) -> str:
    """For API clients without a confirmation panel."""
    summary = prepared.get("summary", {})
    current = summary.get("current", {})
    action = prepared.get("action_type", "BOOK")
    if action == "CANCEL":
        lead = f"Cancel appointment {current.get('booking_reference')} on {when(current.get('start_at'))}."
    elif action == "RESCHEDULE":
        lead = (f"Move appointment {current.get('booking_reference')} from {when(current.get('start_at'))} "
                f"to {when(summary.get('new_start_at'))}.")
    else:
        services = ", ".join(s.get("name", "") for s in summary.get("services", []))
        lead = (f"Book {services} with {summary.get('stylist')} on {when(summary.get('start_at'))} "
                f"for {summary.get('customer_name')}, total INR {summary.get('total_amount')}.")
    return f"{lead}\nNothing has changed yet. Please confirm to go ahead."


def strip_markdown(text: str) -> str:
    """The chat window shows text as written."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    return re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 (\2)", text)


_LIST_ITEM = re.compile(r"^\s*(?:\d{1,2}[.)]|[-*•])\s+")
CARD_LEAD = {"services": "Please choose from the services below.",
             "slots": "Please pick a time below."}


def drop_listed_choices(text: str, card_type: str) -> str:
    """Remove a list the card underneath already shows, keeping the sentences around it."""
    lines = text.split("\n")
    if sum(bool(_LIST_ITEM.match(line)) for line in lines) < 2:
        return text
    kept, in_list = [], False
    for line in lines:
        if _LIST_ITEM.match(line):
            in_list = True
        elif in_list and (not line.strip() or line[0].isspace()):
            continue
        else:
            in_list = False
            if line.strip():
                # A sentence that introduced the list now introduces the card.
                kept.append(re.sub(r":$", ".", line.strip()))
    return "\n".join(kept) or CARD_LEAD[card_type]


def guard_reply(text: str, messages: list, web: bool) -> str:
    """Replace model wording wherever it could mislead about a change."""
    turn = this_turn(messages)
    succeeded = {m.name for m in _tool_messages(turn) if tool_result(m).get("ok")}
    prepared = find_prepared(messages)

    if prepared and succeeded & PREPARE_TOOLS:
        return REVIEW_WEB if web else review_text(prepared)

    if _CLAIM.search(text) and "find_my_appointment" not in succeeded:
        executed = False
        for message in _tool_messages(messages):
            if tool_result(message).get("ok"):
                if message.name in PREPARE_TOOLS:
                    executed = False
                elif message.name in CONFIRM_TOOLS:
                    executed = True
        if not executed:
            if prepared:
                return REVIEW_WEB if web else review_text(prepared)
            return NO_CHANGE

    return strip_markdown(text) if web else text
