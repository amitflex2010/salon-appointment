"""Structured data for the chat window, taken from this turn's tool results.

The model writes the reply; the pickers and summaries the customer clicks are
built from what the backend actually returned, never from the model's text.
"""
from __future__ import annotations

import json

SERVICE_FIELDS = ("name", "category", "description", "duration_minutes", "price")
SLOT_FIELDS = ("stylist_name", "start_at", "duration_minutes", "total_amount")
APPOINTMENT_FIELDS = ("booking_reference", "status", "services", "stylist_name",
                      "start_at", "total_amount", "can_change")


def tool_result(message) -> dict:
    content = message.content
    if isinstance(content, list):
        content = "".join(
            block.get("text", "") if isinstance(block, dict) else str(block) for block in content
        )
    try:
        parsed = json.loads(content)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _pick(source: dict, fields: tuple) -> dict:
    return {key: source[key] for key in fields if key in source}


def _card(name: str, data) -> dict | None:
    if name == "list_services" and isinstance(data, list) and data:
        return {"type": "services", "services": [_pick(s, SERVICE_FIELDS) for s in data]}
    if name == "check_availability" and isinstance(data, list) and data:
        return {"type": "slots", "slots": [_pick(s, SLOT_FIELDS) for s in data]}
    if name == "find_next_availability" and isinstance(data, list) and data:
        return {"type": "slots",
                "slots": [_pick(s, SLOT_FIELDS) for day in data for s in day.get("slots", [])]}
    if name == "find_my_appointment" and isinstance(data, dict):
        return {"type": "appointment", "appointment": _pick(data, APPOINTMENT_FIELDS)}
    if name == "confirm_booking" and isinstance(data, dict) and data.get("appointment"):
        appointment = data["appointment"]
        return {"type": "receipt", "action": "BOOK",
                **_pick(appointment, ("booking_reference", "start_at", "total_amount"))}
    if name == "confirm_appointment_change" and isinstance(data, dict) and data.get("action_type"):
        return {"type": "receipt", "action": data["action_type"],
                **_pick(data, ("booking_reference", "start_at"))}
    return None


def build_cards(messages: list, has_pending_action: bool = False) -> list[dict]:
    """At most one card: the furthest point this turn reached in the journey."""
    latest_turn = []
    for message in reversed(messages):
        if getattr(message, "type", None) == "human":
            break
        latest_turn.append(message)

    found: dict[str, dict] = {}
    for message in reversed(latest_turn):
        if getattr(message, "type", None) != "tool":
            continue
        result = tool_result(message)
        card = _card(message.name, result.get("data")) if result.get("ok") else None
        if card:
            found[card["type"]] = card

    # While an approval is pending, the confirmation panel is the only next step.
    order = ("receipt",) if has_pending_action else ("receipt", "appointment", "slots", "services")
    return next(([found[kind]] for kind in order if kind in found), [])
