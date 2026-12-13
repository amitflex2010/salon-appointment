"""Read-heavy load profile for the Salon Booking API or AI Agent.

Booking API profile: GET /services, /stylists and /availability.
AI Agent profile: set LOAD_TEST_CHAT=true and provide LOAD_TEST_API_KEY.
Chat requests invoke the configured LLM and may incur provider charges.
"""
from __future__ import annotations

import os
from datetime import date, timedelta
from uuid import uuid4

from locust import HttpUser, between, task


class SalonApiUser(HttpUser):
    wait_time = between(0.5, 2.0)

    def on_start(self):
        self.chat_mode = os.getenv("LOAD_TEST_CHAT", "false").lower() == "true"
        self.api_key = os.getenv("LOAD_TEST_API_KEY", "")
        self.thread_id = f"load-{uuid4()}"
        self.service_ids: list[str] = []
        self.stylist_id: str | None = None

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
                "thread_id": self.thread_id,
                "message": "List the salon services briefly.",
                "confirm_action": False,
            },
            name="POST /chat (LLM-backed)",
        )
