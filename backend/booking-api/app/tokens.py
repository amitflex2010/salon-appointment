"""Short-lived signed tokens for the account page and the admin dashboard."""
import base64
import hashlib
import hmac
import json
import time

from .config import settings


def _signature(body: str, purpose: str) -> str:
    # A separate key per purpose, so one kind of token can never pass as another.
    secret = settings.token_secret or settings.api_key
    key = hmac.new(secret.encode(), purpose.encode(), hashlib.sha256).digest()
    return hmac.new(key, body.encode(), hashlib.sha256).hexdigest()


def issue(purpose: str, claims: dict, seconds: int) -> str:
    payload = {**claims, "exp": int(time.time()) + seconds}
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
    return f"{body}.{_signature(body, purpose)}"


def read(purpose: str, token: str) -> dict | None:
    body, _, signature = token.partition(".")
    if not hmac.compare_digest(_signature(body, purpose).encode(), signature.encode()):
        return None
    claims = json.loads(base64.urlsafe_b64decode(body))
    return claims if claims["exp"] > time.time() else None


def bearer(authorization: str | None) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    return token if scheme.lower() == "bearer" else ""
