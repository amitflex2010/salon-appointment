# Salon Appointment MCP Server — Sprint 2

Sprint 2 adds a Python MCP server in front of the Sprint 1 FastAPI Booking API.

## Architecture

```text
MCP Host (MCP Inspector / future LangGraph / n8n)
                  |
                  | Streamable HTTP: /mcp
                  v
        Python MCP Server :8001
                  |
                  | HTTP + X-API-Key
                  v
          FastAPI Booking API :8000
                  |
                  v
             PostgreSQL
```

The MCP server is an adapter, not a second booking engine. Availability rules,
transaction handling, and double-booking protection remain in the Booking API/database.

## Tools exposed

| Tool | Backend operation |
|---|---|
| `list_services` | `GET /services` |
| `list_stylists` | `GET /stylists` |
| `check_availability` | `GET /availability` |
| `book_appointment` | `POST /appointments` |
| `get_appointment` | `GET /appointments/{id}` |
| `reschedule_appointment` | `PATCH /appointments/{id}/reschedule` |
| `cancel_appointment` | `POST /appointments/{id}/cancel` |

## Start the stack

From the project root:

```bash
cp .env.example .env
# Set strong POSTGRES_PASSWORD and API_KEY values in .env
docker compose up --build -d
docker compose ps
docker compose logs -f mcp-server
```

Endpoints:
- FastAPI Swagger: http://localhost:8000/docs
- FastAPI readiness: http://localhost:8000/health/ready
- MCP Streamable HTTP endpoint: http://localhost:8001/mcp

The MCP endpoint is published only on `127.0.0.1` for local development.

## Test with MCP Inspector

Install Node.js if needed, then:

```bash
npx -y @modelcontextprotocol/inspector
```

Choose Streamable HTTP and connect to:

```text
http://localhost:8001/mcp
```

List tools. You should see all seven tools. Try `list_services` and
`list_stylists` first. Use the UUIDs returned by those tools for subsequent calls.

## Test from an MCP client

```python
import asyncio
from mcp import Client

async def main():
    async with Client("http://localhost:8001/mcp") as client:
        tools = await client.list_tools()
        print([tool.name for tool in tools])
        result = await client.call_tool("list_services", {})
        print(result.structured_content)

asyncio.run(main())
```

## Tool call examples

`check_availability`:

```json
{
  "date": "2026-12-14",
  "service_ids": ["<CLASSIC_HAIRCUT_UUID>"]
}
```

`book_appointment`:

```json
{
  "customer_name": "Amit",
  "customer_phone": "+919876543210",
  "customer_email": "amit@example.com",
  "service_ids": ["<CLASSIC_HAIRCUT_UUID>"],
  "stylist_id": "<PRIYA_UUID>",
  "start_at": "2026-12-14T10:00:00+05:30",
  "idempotency_key": "mcp-session-123-booking-001"
}
```

Call `book_appointment` only after the customer explicitly confirms the
displayed details. Success returns `ok: true`; a conflict returns `ok: false`
with status 409.

## Error contract

Success:
```json
{"ok": true, "data": {"...": "..."}}
```

API/business error:
```json
{"ok": false, "status_code": 409, "error": "Requested slot is no longer available"}
```

Service unavailable:
```json
{"ok": false, "status_code": 503, "error": "Booking service is temporarily unavailable."}
```

## Local development without Docker

```bash
cd backend/mcp-server
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

export BOOKING_API_URL=http://localhost:8000
export BOOKING_API_KEY='same-value-as-API_KEY-in-root-.env'
export MCP_HOST=127.0.0.1
export MCP_PORT=8001

python -m app.server
```

## Run validation tests

```bash
cd backend/mcp-server
pip install -r requirements.txt
pip install -r tests/requirements-test.txt
PYTHONPATH=. pytest -q
```

## Security notes

- The MCP service sends `BOOKING_API_KEY` to the internal Booking API. It is
  never returned to the MCP caller.
- The MCP endpoint is loopback-published for local development; do not expose
  it directly to the public internet.
- This POC does not yet implement MCP OAuth or per-customer identity propagation.
- Before public deployment, add MCP transport authentication (OAuth/JWT or a
  trusted gateway), TLS, rate limits, request auditing, and customer-level
  ownership checks in the Booking API.
- The existing API key authenticates a service, not an end customer.
- Keep secrets out of source control and rotate them if exposed.

## Sprint 2 acceptance checklist

- [ ] MCP container starts and reaches Booking API
- [ ] MCP Inspector connects over Streamable HTTP
- [ ] All seven tools appear in discovery
- [ ] `list_services` returns five seeded services
- [ ] `list_stylists` returns three seeded stylists
- [ ] `check_availability` returns live slots
- [ ] `book_appointment` creates a booking after explicit confirmation
- [ ] `get_appointment` returns the created booking
- [ ] `reschedule_appointment` calls the FastAPI endpoint
- [ ] `cancel_appointment` cancels the booking
- [ ] Overlapping booking returns a structured 409 result
