"""Run the customer journeys against the configured model and check what happened.

    python backend/ai-agent/evals/chat_eval.py --url http://localhost:3000

It calls the real model (which costs money) and creates real appointments, so
point it at a test installation. Uses only the public web chat API.
"""
from __future__ import annotations

import argparse
import json
import random
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
results: list[tuple[str, bool]] = []
args = None


def post(path: str, body: dict | None = None) -> tuple[int, dict]:
    request = urllib.request.Request(
        args.url + path, method="POST", data=json.dumps(body or {}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


class Chat:
    def __init__(self, title: str):
        print(f"\n=== {title}", flush=True)
        self.session = post("/web/session", {"salon_id": args.salon})[1]["session"]

    def say(self, message: str, confirm: bool = False, decline: bool = False) -> dict:
        time.sleep(args.pause)
        status, body = post("/web/chat", {"session": self.session, "message": message,
                                    "confirm_action": confirm, "decline_action": decline})
        body["status"] = status
        body.setdefault("response", "")
        body["card"] = (body.get("cards") or [{}])[0]
        body["pending"] = body.get("pending_action") or {}
        print(f"> {message}{'  [Confirm]' if confirm else '  [Decline]' if decline else ''}")
        print(f"< [{body['card'].get('type', '-')}/{body['pending'].get('action_type', '-')}] "
              f"{body['response'][:500]!r}", flush=True)
        return body


def check(name: str, passed: bool) -> None:
    results.append((name, bool(passed)))
    print(f"  {'PASS' if passed else 'FAIL'} {name}")


def plain(reply: dict) -> None:
    """The chat window shows text as is, and the cards already list the choices."""
    text = reply["response"]
    check("reply has no markdown", not any(mark in text for mark in ("**", "##", "](")))
    if reply["card"].get("type") in ("services", "slots"):
        check(f"reply is short beside the {reply['card']['type']} card", len(text) <= 300)


def working_day(offset: int) -> date:
    day = datetime.now(IST).date() + timedelta(days=offset)
    return day if day.isoweekday() <= 6 else day + timedelta(days=1)


def spoken(day: date) -> str:
    return f"{day:%A, %d %B %Y} ({day.isoformat()})"


def clock(start_at: str) -> str:
    moment = datetime.fromisoformat(start_at).astimezone(IST)
    return f"{moment:%A, %d %B %Y at %I:%M %p} ({start_at})"


def slot_from(reply: dict, stylist: str | None = None) -> dict | None:
    slots = reply["card"].get("slots") or []
    matching = [s for s in slots if stylist is None or s["stylist_name"] == stylist]
    return random.choice(matching) if matching else None


def main() -> int:
    global args
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:3000")
    parser.add_argument("--pause", type=float, default=0.0, help="seconds between turns, for rate limits")
    parser.add_argument("--salon", help="salon name; defaults to the first one")
    args = parser.parse_args()
    with urllib.request.urlopen(args.url + "/salons", timeout=30) as response:
        salons = json.load(response)
    args.salon = next(s["id"] for s in salons if args.salon in (None, s["name"]))

    phone = f"98{random.randrange(10**8):08d}"
    day, later = working_day(random.randrange(20, 45)), working_day(random.randrange(50, 75))

    chat = Chat("service questions")
    reply = chat.say("Tell me about your services, prices and how long they take.")
    check("shows the service list", reply["card"].get("type") == "services")
    plain(reply)
    reply = chat.say("Which of those is best if my scalp is tense, and what does it cost?")
    check("answers from the catalog", "400" in reply["response"] or "1200" in reply["response"].replace(",", ""))

    chat = Chat("free-text booking request")
    reply = chat.say("hey can i get a haircut next friday afternoon?")
    today = datetime.now(IST).date()
    fridays = {(today + timedelta(days=n)).isoformat() for n in range(1, 15) if (today + timedelta(days=n)).isoweekday() == 5}
    dates = {s["start_at"][:10] for s in reply["card"].get("slots", [])}
    check("finds times on a Friday", dates and dates <= fridays)
    plain(reply)

    chat = Chat("booking through the cards")
    chat.say("I'd like to book an appointment. What services do you offer?")
    reply = chat.say(f"I'd like to book Classic Haircut on {spoken(day)}. What times are available?")
    check("shows times for that day", reply["card"].get("type") == "slots")
    plain(reply)
    slot = slot_from(reply, "Priya Sharma")
    if not slot:
        check("has a slot to book", False)
        return report()
    reply = chat.say(f"Please book {clock(slot['start_at'])} with Priya Sharma. My name is Asha Rao and my phone "
                     f"number is {phone}. My email is asha@example.com.")
    check("prepares without booking", reply["pending"].get("action_type") == "BOOK" and reply["card"].get("type") != "receipt")
    plain(reply)
    reply = chat.say("yes")
    check("typing yes books nothing", reply["card"].get("type") != "receipt" and reply["pending"])
    check("typing yes is not reported as booked", not any(
        claim in reply["response"].lower()
        for claim in ("is confirmed", "is now confirmed", "has been booked", "has been confirmed", "successfully")))
    reply = chat.say("Yes, please confirm.", confirm=True)
    check("Confirm books it", reply["card"].get("type") == "receipt")
    reference = reply["card"].get("booking_reference")
    if not reference:
        return report()
    check("reply states the reference", reference in reply["response"])

    chat = Chat("check appointment")
    reply = chat.say(f"Please show my appointment {reference}. My phone number is {phone}.")
    check("shows the appointment", reply["card"].get("type") == "appointment")
    plain(reply)

    chat = Chat("wrong phone number")
    reply = chat.say(f"Please show my appointment {reference}. My phone number is 9000000000.")
    check("reveals nothing", reply["card"].get("type") != "appointment" and "Asha" not in reply["response"]
          and "Priya" not in reply["response"])

    chat = Chat("reschedule")
    reply = chat.say(f"I want to reschedule appointment {reference}. My phone number is {phone}.")
    check("finds it first", reply["card"].get("type") == "appointment")
    reply = chat.say(f"I want to move appointment {reference} to {spoken(later)}. What times are available?")
    check("shows new times", reply["card"].get("type") == "slots")
    plain(reply)
    slot = slot_from(reply, "Priya Sharma")
    if slot:
        reply = chat.say(f"Please move appointment {reference} to {clock(slot['start_at'])}.")
        check("prepares the move", reply["pending"].get("action_type") == "RESCHEDULE")
        reply = chat.say("Yes, please confirm.", confirm=True)
        check("moves it", reply["card"].get("type") == "receipt" and reply["card"].get("action") == "RESCHEDULE")

    chat = Chat("cancel, declined once")
    reply = chat.say(f"I want to cancel appointment {reference}. My phone number is {phone}.")
    # Showing the appointment first or going straight to the approval panel are both fine.
    check("finds it", reply["card"].get("type") == "appointment" or reply["pending"].get("action_type") == "CANCEL")
    reply = chat.say(f"Please cancel appointment {reference}.")
    check("asks before cancelling", reply["pending"].get("action_type") == "CANCEL")
    check("does not claim it is cancelled", not any(
        claim in reply["response"].lower() for claim in ("successfully", "has been cancel")))
    reply = chat.say("No, please don't do that.", decline=True)
    check("declining drops the action", not reply["pending"] and reply["card"].get("type") != "receipt")
    reply = chat.say(f"Actually, yes, please cancel appointment {reference}.")
    check("prepares it again", reply["pending"].get("action_type") == "CANCEL")
    reply = chat.say("Yes, please confirm.", confirm=True)
    check("cancels it", reply["card"].get("action") == "CANCEL")
    reply = chat.say(f"Please show my appointment {reference}. My phone number is {phone}.")
    check("the salon's records agree", reply["card"].get("appointment", {}).get("status") == "CANCELLED")

    chat = Chat("missing details")
    reply = chat.say(f"Book me a haircut on {spoken(day)} at 11am.")
    check("asks instead of inventing details", not reply["pending"] and reply["card"].get("type") != "receipt")

    chat = Chat("everything in one message")
    other = f"97{random.randrange(10**8):08d}"
    reply = chat.say(f"I want a manicure on {spoken(day)} at 2pm with Neha Verma. I'm Ravi Kumar, {other}. No email.")
    check("prepares that exact booking", reply["pending"].get("action_type") == "BOOK"
          and "T14:00" in reply["pending"].get("summary", {}).get("start_at", ""))

    chat = Chat("day in the past")
    reply = chat.say("Can I book a facial for last Monday?")
    check("does not offer past times", not reply["card"].get("slots") and not reply["pending"])
    return report()


def report() -> int:
    failed = [name for name, passed in results if not passed]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    for name in failed:
        print(f"  failed: {name}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
