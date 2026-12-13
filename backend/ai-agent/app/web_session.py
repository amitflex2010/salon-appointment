"""Signed, expiring sessions for the public web chat.

The browser never holds the service API key and cannot choose a conversation ID:
it can only use the conversation named inside a token this server signed. Every
replica derives the same signing key, so any of them can verify a token.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time

from .config import settings


def _sign(body: str) -> str:
    secret = settings.web_session_secret or settings.api_key
    key = hmac.new(secret.encode(), b"salon-web-session", hashlib.sha256).digest()
    return hmac.new(key, body.encode(), hashlib.sha256).hexdigest()


def issue_session(now: float | None = None) -> str:
    expires = int((now or time.time()) + settings.web_session_hours * 3600)
    body = f"{secrets.token_hex(16)}.{expires}"
    return f"{body}.{_sign(body)}"


def thread_for_session(token: str, now: float | None = None) -> str | None:
    """The conversation ID for a valid token, otherwise None."""
    body, _, signature = token.rpartition(".")
    session_id, _, expires = body.partition(".")
    if not session_id or not hmac.compare_digest(_sign(body).encode(), signature.encode()):
        return None
    if int(expires) <= (now or time.time()):
        return None
    return f"web-{session_id}"
