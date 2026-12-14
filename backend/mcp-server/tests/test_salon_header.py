"""The salon travels in a request header that the model cannot see or choose."""
from types import SimpleNamespace

import pytest

from app import server

SALON = "11111111-1111-1111-1111-111111111111"


@pytest.mark.asyncio
async def test_tools_forward_the_callers_salon(monkeypatch):
    seen = {}

    async def request(method, path, **kwargs):
        seen.update(kwargs, path=path)
        return {"ok": True}

    monkeypatch.setattr(server.booking_api, "request", request)
    await server.list_services(SimpleNamespace(headers={"X-Salon-ID": SALON}))
    assert seen["salon_id"] == SALON and seen["path"] == "/services"
    with pytest.raises(ValueError):
        await server.list_services(SimpleNamespace(headers={}))


@pytest.mark.asyncio
async def test_no_tool_asks_the_model_for_the_salon():
    for tool in await server.mcp.list_tools():
        assert not {"ctx", "salon_id"} & set(tool.input_schema.get("properties", {})), tool.name
