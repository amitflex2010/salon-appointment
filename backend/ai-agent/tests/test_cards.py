import json

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.cards import build_cards


def tool(name, data, ok=True):
    return ToolMessage(content=json.dumps({"ok": ok, "data": data}), name=name, tool_call_id="c")


SERVICE = {"id": "s-1", "name": "Classic Haircut", "price": "500.00"}
SLOT = {"stylist_id": "p-1", "stylist_name": "Priya", "start_at": "2026-12-18T11:00:00+05:30"}


def test_cards_come_from_this_turn_only_and_drop_internal_ids():
    history = [HumanMessage("services?"), tool("list_services", [SERVICE]), AIMessage("..."),
               HumanMessage("thanks"), AIMessage("welcome")]
    assert build_cards(history) == []
    [card] = build_cards(history[:3])
    assert card == {"type": "services", "services": [{"name": "Classic Haircut", "price": "500.00"}]}


def test_later_step_of_the_journey_wins():
    turn = [HumanMessage("x"), tool("list_services", [SERVICE]), tool("check_availability", [SLOT])]
    [card] = build_cards(turn)
    assert card["type"] == "slots" and "stylist_id" not in card["slots"][0]
    assert build_cards(turn, has_pending_action=True) == []


def test_failed_or_empty_results_make_no_card():
    assert build_cards([HumanMessage("x"), tool("check_availability", [])]) == []
    assert build_cards([HumanMessage("x"), tool("find_my_appointment", {}, ok=False)]) == []


def test_receipt_never_carries_a_token():
    [card] = build_cards([HumanMessage("yes"), tool("confirm_booking", {"appointment": {
        "booking_reference": "ABC123", "booking_id": "u", "start_at": "t"}})])
    assert card == {"type": "receipt", "action": "BOOK", "booking_reference": "ABC123", "start_at": "t"}
