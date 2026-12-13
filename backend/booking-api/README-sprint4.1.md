# Sprint 4.1 — Reliable booking confirmation

## Existing database upgrade

The normal Docker init scripts only run on an empty PostgreSQL volume. For an existing POC database, run this once from the project root in PowerShell:

```powershell
Get-Content -Raw database/migrations/004_sprint4_1_pending_actions.sql | docker compose exec -T postgres psql -U salon_user -d salon_db
```

Replace database/user names if your `.env` uses different values. Do not run `docker compose down -v`; that deletes local POC data.

For a fresh database, `database/schema.sql` now creates `pending_actions`.

## Booking lifecycle

1. The agent gathers customer, service, stylist, date and time.
2. MCP `prepare_booking` calls `POST /pending-actions/booking`.
3. Booking API validates the stylist, services, schedule and current conflict state; persists an immutable payload and returns a five-minute, single-use confirmation token plus summary.
4. Agent presents the summary. The token is internal and must never be displayed to the customer.
5. The client sends the next chat turn with `confirm_action=true` only after the customer approves that exact summary.
6. LangGraph exposes `confirm_booking` only on that request. MCP calls `POST /pending-actions/{action_id}/confirm`.
7. Booking API checks token hash, thread binding, expiry, payload hash and pending status, then invokes the existing booking service. The appointment uses the pending action's unique idempotency key.
8. Repeated confirmation returns the existing appointment result rather than creating a second appointment.

Legacy direct mutation MCP tools remain in the MCP server for compatibility but are filtered out by the AI agent. The AI agent uses the pending-action tools for booking.

## Endpoints

All require `X-API-Key`:

- `POST /pending-actions/booking`
- `POST /pending-actions/{action_id}/confirm`
- `POST /pending-actions/{action_id}/reject`

## Manual migration and rebuild

```powershell
Get-Content -Raw database/migrations/004_sprint4_1_pending_actions.sql | docker compose exec -T postgres psql -U salon_user -d salon_db
docker compose up -d --build booking-api mcp-server ai-agent
docker compose ps
```

## Test flow

Use a fresh `thread_id` (at least 8 characters). Ask for a booking and let the agent prepare a slot. It should present a summary and ask for confirmation. Then send the exact approval with `confirm_action=true`. The response should contain the actual booking ID and `EXECUTED` result.

To test rejection, say no while `confirm_action=false`. To test expiry, wait over five minutes before confirming. To test duplicate protection, repeat the same confirmation turn after successful execution; the API should return the same booking ID.

## Security boundary

The shared `X-API-Key` is service-to-service authentication, not customer identity. This remains a local POC design. A public deployment needs customer authentication/authorization and rate limiting; never expose the internal confirmation endpoints directly to untrusted clients.
