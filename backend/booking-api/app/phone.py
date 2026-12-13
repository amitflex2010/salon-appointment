"""Phone numbers are stored in one form so that one customer is one record."""
import re

from .config import settings


def normalize_phone(value: str) -> str:
    """Return +<country><number>. Raises ValueError for anything else."""
    compact = re.sub(r"[\s\-().]", "", value or "")
    if not re.fullmatch(r"\+?\d{7,15}", compact):
        raise ValueError("Phone number must contain 7 to 15 digits")
    if compact.startswith("+"):
        return compact
    code = settings.default_country_code
    if len(compact) == 11 and compact.startswith("0"):
        compact = compact[1:]
    if len(compact) == 10:
        return f"+{code}{compact}"
    return f"+{compact}"


def same_phone(left: str, right: str) -> bool:
    try:
        return normalize_phone(left) == normalize_phone(right)
    except ValueError:
        return False
