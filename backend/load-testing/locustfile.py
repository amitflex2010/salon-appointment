"""Read-heavy load profile for the Salon Booking API or AI Agent.

Booking API profile: GET /services, /stylists and /availability.
AI Agent profile: set LOAD_TEST_CHAT=true and provide LOAD_TEST_API_KEY.
Chat requests invoke the configured LLM and may incur provider charges.
"""
from __future__ import annotations

import os
from datetime import date, timedelta
from uuid import uuid4

from locust import HttpUser, between, events, task

rate_limited = 0


@events.request.add_listener
def count_rate_limited(response=None, **kwargs):
    global rate_limited
    if response is not None and response.status_code == 429:
        rate_limited += 1


@events.quitting.add_listener
def fail_if_rate_limited(environment, **kwargs):
    # A throttled run measures the limiter, not the service.
    if rate_limited:
        environment.process_exit_code = 1
        print(f"INVALID RUN: {rate_limited} requests were rate limited. "
              "Start the stack with docker-compose.load.yml to measure capacity.")


class SalonApiUser(HttpUser):
    wait_time = between(0.5, 2.0)

    def on_start(self):
        self.chat_mode = os.getenv("LOAD_TEST_CHAT", "false").lower() == "true"
        self.api_key = os.getenv("LOAD_TEST_API_KEY", "")
        self.thread_id = f"load-{uuid4()}"
        self.service_ids: list[str] = []
        self.stylist_id: str | None = None

        salons = self.client.get("/salons", name="GET /salons") if not self.chat_mode else None
        self.salon_id = os.getenv("LOAD_TEST_SALON_ID") or (salons.json()[0]["id"] if salons is not None else "")
        if self.chat_mode and not self.salon_id:
            raise RuntimeError("LOAD_TEST_SALON_ID is required when LOAD_TEST_CHAT=true")
        self.client.headers["X-Salon-ID"] = self.salon_id

        if self.chat_mode and not self.api_key:
            raise RuntimeError("LOAD_TEST_API_KEY is required when LOAD_TEST_CHAT=true")

        if not self.chat_mode:
            response = self.client.get("/services", name="GET /services")
            if response.ok:
                self.service_ids = [item["id"] for item in response.json()[:1]]
            stylists = self.client.get("/stylists", name="GET /stylists")
            if stylists.ok and stylists.json():
                self.stylist_id = stylists.json()[0]["id"]

    @task(5)
    def list_services(self):
        if not self.chat_mode:
            self.client.get("/services", name="GET /services")

    @task(3)
    def list_stylists(self):
        if not self.chat_mode:
            self.client.get("/stylists", name="GET /stylists")

    @task(2)
    def check_availability(self):
        if self.chat_mode or not self.service_ids:
            return
        requested = date.today() + timedelta(days=10)
        while requested.isoweekday() > 6:
            requested += timedelta(days=1)
        params = [("date", requested.isoformat()), ("service_ids", self.service_ids[0])]
        if self.stylist_id:
            params.append(("stylist_id", self.stylist_id))
        self.client.get("/availability", params=params, name="GET /availability")

    @task(1)
    def chat_turn(self):
        if not self.chat_mode:
            return
        self.client.post(
            "/chat",
            headers={"X-API-Key": self.api_key},
            json={
                "salon_id": self.salon_id,
                "thread_id": self.thread_id,
                "message": "List the salon services briefly.",
                "confirm_action": False,
            },
            name="POST /chat (LLM-backed)",
        )
