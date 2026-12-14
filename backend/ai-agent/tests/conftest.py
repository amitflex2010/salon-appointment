import pytest

from app import main
from app.salon import Salon


@pytest.fixture(autouse=True)
def salon_with_chat(monkeypatch):
    """Stands in for the booking API: any salon exists and has a key."""

    async def fetch(salon_id):
        return Salon(id=str(salon_id), openai_api_key="sk-test")

    monkeypatch.setattr(main, "fetch_salon", fetch)
