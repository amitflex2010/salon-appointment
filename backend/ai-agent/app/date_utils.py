from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TIMEZONE = ZoneInfo("Asia/Kolkata")


def get_current_datetime():
    return datetime.now(TIMEZONE)


def resolve_relative_date(value: str):
    today = get_current_datetime().date()

    mapping = {
        "today": today,
        "tomorrow": today + timedelta(days=1),
        "day after tomorrow": today + timedelta(days=2),
    }

    return mapping.get(value.lower().strip())