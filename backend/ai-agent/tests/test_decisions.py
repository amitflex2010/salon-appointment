import json

import pytest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.decisions import (NO_CHANGE, REVIEW_WEB, UNKNOWN, decision_call, decision_reply,
                           drop_listed_choices,
                           find_prepared, guard_reply, strip_markdown)


def tool(name, data=None, ok=True, **extra):
    return ToolMessage(content=json.dumps({"ok": ok, "data": data, **extra}), name=name, tool_call_id="c")


PREPARED = {"action_id": "a1", "confirmation_token": "secret", "action_type": "CANCEL",
            "summary": {"current": {"booking_reference": "ABC", "start_at": "2027-01-11T16:00:00+05:30"}}}
CLAIM = "Your appointment has been **successfully cancelled**."


def test_confirm_and_decline_pick_the_tool_without_the_model():
    assert decision_call(PREPARED, "t", True)["name"] == "confirm_appointment_change"
    assert decision_call({**PREPARED, "action_type": "BOOK"}, "t", True)["name"] == "confirm_booking"
    assert decision_call(PREPARED, "t", False)["name"] == "reject_booking"


def test_resolved_actions_cannot_be_decided_again():
    history = [tool("prepare_cancellation", PREPARED)]
    assert find_prepared(history)["action_id"] == "a1"
    assert find_prepared(history + [tool("reject_booking", {})]) is None


def test_false_success_claim_is_replaced_while_waiting():
    history = [HumanMessage("cancel"), tool("prepare_cancellation", PREPARED), AIMessage("ok"),
               HumanMessage("please cancel")]
    assert guard_reply(CLAIM, history, web=True) == REVIEW_WEB
    api = guard_reply(CLAIM, history, web=False)
    assert "Cancel appointment ABC" in api and "Nothing has changed" in api


def test_false_success_claim_is_replaced_after_a_rejection_or_from_nowhere():
    rejected = [tool("prepare_cancellation", PREPARED), tool("reject_booking", {}), HumanMessage("well?")]
    assert guard_reply(CLAIM, rejected, web=True) == NO_CHANGE
    assert guard_reply(CLAIM, [HumanMessage("cancel it")], web=True) == NO_CHANGE


def test_true_statements_are_kept():
    done = [tool("prepare_cancellation", PREPARED), tool("confirm_appointment_change", {}),
            HumanMessage("did it work?")]
    assert guard_reply(CLAIM, done, web=True) == "Your appointment has been successfully cancelled."
    looked_up = [HumanMessage("status?"), tool("find_my_appointment", {"status": "CANCELLED"})]
    assert guard_reply("It has been cancelled.", looked_up, web=True) == "It has been cancelled."


def test_decision_replies_follow_the_backend_result():
    done = tool("confirm_appointment_change", {"action_type": "CANCEL", "booking_reference": "ABC"})
    assert decision_reply(done, True) == "Your appointment ABC is cancelled."
    assert decision_reply(tool("confirm_booking", ok=False, outcome_unknown=True), True) == UNKNOWN
    expired = tool("confirm_booking", ok=False, status_code=410, error="Token expired.")
    assert "Nothing has changed" in decision_reply(expired, True)


def test_markdown_is_removed_but_text_is_kept():
    assert strip_markdown("## Hi\n**Bold** [map](https://x.example)") == "Hi\nBold map (https://x.example)"


def test_lists_shown_by_a_card_are_dropped_but_sentences_stay():
    text = "Here are the times:\n\n1. 9:00 AM\n   with Priya\n2. 9:30 AM\n\nWhich suits you?"
    assert drop_listed_choices(text, "slots") == "Here are the times.\nWhich suits you?"
    assert drop_listed_choices("- A\n- B", "services") == "Please choose from the services below."
    answer = "Hair Spa includes a wash - about 60 minutes."
    assert drop_listed_choices(answer, "services") == answer


@pytest.mark.parametrize("claim", ["Your booking is now confirmed!", "Your appointment is confirmed."])
def test_an_unconfirmed_booking_is_never_reported_as_confirmed(claim):
    assert guard_reply(claim, [], web=True) == NO_CHANGE

