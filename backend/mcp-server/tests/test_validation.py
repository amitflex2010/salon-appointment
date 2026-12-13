import pytest
from app.validation import validate_date, validate_offset_datetime, validate_uuid


def test_validate_date():
    assert validate_date("2026-12-13") == "2026-12-13"


def test_reject_bad_date():
    with pytest.raises(ValueError):
        validate_date("13-12-2026")


def test_validate_offset_datetime():
    assert validate_offset_datetime(
        "2026-12-13T10:00:00+05:30", "start_at"
    ) == "2026-12-13T10:00:00+05:30"


def test_reject_naive_datetime():
    with pytest.raises(ValueError):
        validate_offset_datetime("2026-12-13T10:00:00", "start_at")


def test_validate_uuid():
    value = "a1354a1b-ab58-4495-ba21-f1e2ea4b9c1e"
    assert validate_uuid(value, "service_id") == value


def test_reject_bad_uuid():
    with pytest.raises(ValueError):
        validate_uuid("not-a-uuid", "service_id")
