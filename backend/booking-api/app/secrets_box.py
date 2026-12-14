"""Encrypts the secrets salons store in the database (their OpenAI keys)."""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from .config import settings


class EncryptionKeyError(RuntimeError):
    pass


def _box() -> Fernet:
    if not settings.settings_encryption_key:
        raise EncryptionKeyError("Set SETTINGS_ENCRYPTION_KEY to store or read salon secrets")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(settings.settings_encryption_key.encode()).digest()))


def encrypt(value: str) -> str:
    return _box().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return _box().decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise EncryptionKeyError("SETTINGS_ENCRYPTION_KEY does not match the stored secrets") from exc
