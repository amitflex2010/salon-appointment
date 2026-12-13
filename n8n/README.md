# Sprint 3 — n8n event automation

## What is included

- n8n added to Docker Compose at `http://localhost:5678` (host loopback only).
- PostgreSQL transactional outbox now emits events for confirmation, reschedule and cancellation.
- FastAPI internal endpoints lease outbox events, mark them processed, or schedule a retry.
- Importable workflow starter: `workflows/01-outbox-dispatcher-starter.json`.

The MCP server remains an adapter to FastAPI. n8n calls FastAPI's internal outbox API; it does not connect to PostgreSQL and does not call MCP to perform calendar side effects. LangGraph can continue to use the same MCP tools independently.

## 1. Upgrade an existing Sprint 2 database

If you already ran Sprint 2 and have a persistent Docker volume, the edited `schema.sql` will **not** be re-run automatically. Apply this migration once:

```powershell
Get-Content -Raw database/migrations/003_sprint3_outbox_calendar.sql | docker compose exec -T postgres psql -U salon_user -d salon_db
```

Replace `salon_user` / `salon_db` if your `.env` uses different values. For a brand-new database, the updated `schema.sql` includes the columns already.

## 2. Configure and start n8n

Add a stable, random `N8N_ENCRYPTION_KEY` to `.env` (32+ characters; do not rotate it after saving credentials unless you intentionally reconfigure them). Then:

```powershell
docker compose up --build -d
docker compose ps
docker compose logs -f n8n
```

Open `http://localhost:5678` and complete the initial n8n owner setup. The n8n container reaches the API at `http://booking-api:8000`, not `localhost`.

## 3. Configure credentials in n8n

Create an **HTTP Header Auth** credential:

- Name: `Salon Booking API Header Auth`
- Header name: `X-API-Key`
- Header value: the exact `API_KEY` value from your root `.env`

Do not paste the API key into workflow node parameters or export files.

Connect your Google account in n8n using the Google Calendar credential supported by your n8n version. Grant the minimum calendar permissions required. Each stylist should have `google_calendar_id` configured in the `stylists` table; if blank, the workflow starter uses `primary` as a fallback. For a real multi-stylist salon, set each stylist's actual calendar ID.

## 4. Import and finish the workflow

1. In n8n, choose **Workflows → Import from File**.
2. Import `workflows/01-outbox-dispatcher-starter.json`.
3. Open **Claim Outbox Events** and select the `Salon Booking API Header Auth` credential.
4. The workflow polls every minute, claims up to 10 events with a five-minute lease, splits them, and routes each event to a preparation node.
5. After each `Prepare Calendar ...` node, add the matching Google Calendar action:

| Event type | Google Calendar action | Values from prepared item |
|---|---|---|
| `APPOINTMENT_CONFIRMED` | Create event | Calendar = `{{$json.calendarId}}`; Summary = `{{$json.summary}}`; Start = `{{$json.start}}`; End = `{{$json.end}}`; Description = `{{$json.description}}` |
| `APPOINTMENT_RESCHEDULED` | Update event | First GET `/appointments/{{$json.payload.appointment_id}}` from FastAPI; use its latest `calendar_event_id`, then update summary/start/end/description as above |
| `APPOINTMENT_CANCELLED` | Delete event | First GET `/appointments/{{$json.payload.appointment_id}}` from FastAPI; use its latest `calendar_event_id`, then delete it |

6. For update and delete branches, fetch the current appointment from `GET http://booking-api:8000/appointments/{{$json.payload.appointment_id}}` (same header credential) before the Calendar action. This matters because a reschedule/cancel outbox payload may have been created before the original calendar-create event finished, so its snapshotted `calendar_event_id` can be empty. Use the latest `calendar_event_id` returned by this GET.
7. After a successful create/update action, add an HTTP Request node:
   - Method: `POST`
   - URL: `http://booking-api:8000/internal/outbox/{{$json.id}}/complete`
   - Authentication: `Salon Booking API Header Auth`
   - JSON body for create/update: `{ "calendar_event_id": "<Google Calendar node output event id>" }`
   - For delete: `{}`

   Map the event ID from the Google Calendar node's output, not from the original input. The complete endpoint stores it on the appointment for later update/delete operations.

8. Add an error route for each Calendar action. On failure, call:
   - Method: `POST`
   - URL: `http://booking-api:8000/internal/outbox/{{$json.id}}/retry`
   - Authentication: `Salon Booking API Header Auth`
   - JSON body: `{ "error": "<error message>" }`

   The API schedules exponential backoff (30 seconds, 60 seconds, 120 seconds … capped at one hour). The lease also recovers events if n8n stops unexpectedly while processing them.
9. Test each event type with a test appointment before activating the workflow.

The JSON is intentionally a starter: calendar nodes and your credential selections are environment-specific and are not preconfigured in an export. Do not activate until the action and completion/retry branches are connected.

## 5. Outbox API contract

All endpoints require `X-API-Key`.

- `POST /internal/outbox/claim` body: `{"batch_size":10,"lease_seconds":300}`
- `POST /internal/outbox/{event_id}/complete` body: `{"calendar_event_id":"..."}` (optional for cancellation)
- `POST /internal/outbox/{event_id}/retry` body: `{"error":"..."}`

Claiming uses PostgreSQL row locks with `SKIP LOCKED`, so concurrent n8n executions do not claim the same live lease. The lease expires if the worker crashes. Event creation is an external side effect and therefore should be made idempotent in the workflow: before creating a new event, check whether an event already exists for that appointment (for example, use a private extended property containing the appointment UUID) and update/reuse it instead of blindly creating a duplicate after an ambiguous timeout.

## 6. Important boundaries

- FastAPI remains the source of truth for appointments, pricing, availability and booking conflicts.
- n8n is responsible for external integrations only; it must never write directly to PostgreSQL.
- The outbox row is committed in the same transaction as the appointment mutation, preventing a successful booking from losing its integration event.
- The n8n UI is exposed only on `127.0.0.1`. Do not expose it directly to the public internet; use a secured reverse proxy/VPN and authentication for shared environments.
- This sprint wires the calendar lifecycle. SMS/WhatsApp/email reminders need a selected provider, consent/opt-out rules and message templates; add that as a separate workflow once the channel is chosen.
