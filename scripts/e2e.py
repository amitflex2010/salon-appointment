"""Full customer and staff journeys against a throwaway Compose stack.

    python scripts/e2e.py          # build, run, remove
    python scripts/e2e.py --keep   # leave the stack up for debugging
    python scripts/e2e.py --real-model   # evaluate the model in .env; costs money

Uses its own project name, ports, database and a stand-in model, so it does not
touch a running installation and costs nothing.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB, ADMIN, API = "http://127.0.0.1:13000", "http://127.0.0.1:13001", "http://127.0.0.1:18000"
KEY, ADMIN_KEY = "e2e-api-key", "e2e-admin-key"
ENV = {
    "POSTGRES_PASSWORD": "e2e-password", "POSTGRES_DB": "salon_db", "POSTGRES_USER": "salon_user",
    "API_KEY": KEY, "ADMIN_API_KEY": ADMIN_KEY, "TOKEN_SECRET": "e2e-token-secret",
    "OPENAI_API_KEY": "stub", "LLM_MODEL": "stub", "N8N_ENCRYPTION_KEY": "e2e-unused-n8n-key",
    "RATE_LIMIT_PER_MINUTE": "1000", "MUTATION_RATE_LIMIT_PER_MINUTE": "1000",
    "CHAT_RATE_LIMIT_PER_MINUTE": "1000", "WEB_CHAT_ENABLED": "true", "BOOKING_MAX_DAYS_AHEAD": "90",
    "BOOKING_MIN_NOTICE_MINUTES": "0", "CHANGE_CUTOFF_MINUTES": "0", "SALON_TIMEZONE": "Asia/Kolkata",
}
SERVICES = ["postgres", "redis", "booking-api", "mcp-server", "stub-model", "ai-agent", "web"]


def compose(*args, env_file):
    command = ["docker", "compose", "--env-file", env_file, "-p", "salon-e2e",
               "-f", "docker-compose.yml", "-f", "docker-compose.e2e.yml", *args]
    subprocess.run(command, cwd=ROOT, env={**os.environ, **ENV}, check=True)


def call(url, body=None, method=None, headers=None, expect=(200, 201, 202)):
    request = urllib.request.Request(
        url, method=method, data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read()
    assert status in expect, f"{url} -> {status}: {raw[:300]!r}"
    try:
        return json.loads(raw)
    except ValueError:
        return raw.decode()


def step(name):
    print(f"-- {name}", flush=True)


def journeys():
    api_key, admin = {"X-API-Key": KEY}, {"X-Admin-Key": ADMIN_KEY}
    session = call(f"{WEB}/web/session", {})["session"]

    def chat(message, **decision):
        return call(f"{WEB}/web/chat", {"session": session, "message": message, **decision})

    def tool(name, **arguments):
        return chat(f"CALL {name} {json.dumps(arguments)}")

    def change(reply, action):
        assert reply["pending_action"]["action_type"] == action, reply
        assert "confirmation_token" not in json.dumps(reply), "token reached the browser"
        done = chat("Yes, please confirm.", confirm_action=True)
        assert done["cards"][0]["type"] == "receipt", done
        return done["cards"][0]

    phone, email = "+919812345678", "e2e@example.com"
    day = date.today() + timedelta(days=3)

    step("services and availability")
    assert tool("list_services")["cards"][0]["type"] == "services"
    service = next(s for s in call(f"{API}/services") if s["name"] == "Classic Haircut")
    slots = call(f"{API}/availability?date={day}&service_ids={service['id']}")
    reply = tool("check_availability", date=str(day), service_ids=[service["id"]])
    assert reply["cards"][0]["type"] == "slots"

    step("typing yes does not book")
    prepared = tool("prepare_booking", thread_id="$THREAD", customer_name="E2E Customer",
                    customer_phone=phone, customer_email=email, service_ids=[service["id"]],
                    stylist_id=slots[0]["stylist_id"], start_at=slots[0]["start_at"])
    assert chat("yes")["cards"] == []
    assert call(f"{ADMIN}/admin/appointments?from={day}&to={day}", headers=admin) == []

    step("book with the Confirm button")
    reference = change(prepared, "BOOK")["booking_reference"]

    step("view, reschedule and cancel")
    found = tool("find_my_appointment", booking_reference=reference, customer_phone=phone)
    assert found["cards"][0]["appointment"]["booking_reference"] == reference
    change(tool("prepare_reschedule", thread_id="$THREAD", booking_reference=reference,
                customer_phone=phone, new_start_at=slots[-1]["start_at"]), "RESCHEDULE")
    change(tool("prepare_cancellation", thread_id="$THREAD", booking_reference=reference,
                customer_phone=phone), "CANCEL")

    step("verify by email code, see history, delete data")
    call(f"{WEB}/account/code", {"phone": phone, "email": email})
    queued = call(f"{API}/internal/notifications/claim", {"batch_size": 50}, headers=api_key)["notifications"]
    mail = next(n for n in queued if n["kind"] == "VERIFICATION")
    code = re.search(r"\b\d{6}\b", mail["text"]).group()
    token = call(f"{WEB}/account/verify", {"phone": phone, "email": email, "code": code})["token"]
    auth = {"Authorization": f"Bearer {token}"}
    account = call(f"{WEB}/account/me", headers=auth)
    assert [a["booking_reference"] for a in account["past"]] == [reference]
    call(f"{WEB}/account/me", method="DELETE", headers=auth)
    call(f"{WEB}/account/me", headers=auth, expect=(401,))

    step("staff: holiday closes the day, reports and audit")
    call(f"{ADMIN}/admin/holidays", {"day": str(day), "name": "E2E"}, headers=admin)
    assert call(f"{API}/availability?date={day}&service_ids={service['id']}") == []
    report = call(f"{ADMIN}/admin/reports?from={day}&to={day}", headers=admin)
    assert report["by_status"]["CANCELLED"] == 1, report
    assert call(f"{ADMIN}/admin/audit", headers=admin)[0]["action"] == "holiday.create"

    step("the public site exposes no admin API")
    public = call(f"{WEB}/admin/services", headers=admin)
    assert isinstance(public, str) and "<div id=\"root\">" in public
    call(f"{WEB}/admin.html", expect=(404,))
    assert "Salon admin" in call(f"{ADMIN}/")


def use_real_model() -> None:
    """Take the model settings, and only those, from .env."""
    lines = (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines()
    values = dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
    ENV.update(OPENAI_API_KEY=values["OPENAI_API_KEY"].strip().strip("\"'"),
               LLM_MODEL=values.get("LLM_MODEL", "").strip() or "gpt-4o-mini",
               E2E_MODEL_URL=values.get("OPENAI_BASE_URL", "").strip())


def main():
    real = "--real-model" in sys.argv
    if real:
        use_real_model()
    with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as empty:
        env_file = empty.name
    try:
        compose("up", "-d", "--build", "--wait", *SERVICES, env_file=env_file)
        if real:
            subprocess.run([sys.executable, "backend/ai-agent/evals/chat_eval.py", "--url", WEB],
                           cwd=ROOT, check=True)
        else:
            journeys()
            print("All journeys passed.")
    except BaseException:
        compose("logs", "--tail=40", "booking-api", "ai-agent", "mcp-server", env_file=env_file)
        raise
    finally:
        if "--keep" not in sys.argv:
            compose("down", "-v", env_file=env_file)
        os.unlink(env_file)


if __name__ == "__main__":
    main()
