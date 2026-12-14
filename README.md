# Salon Appointment Booking POC — Sprint 1

Sprint 1 delivers the local backend foundation:

- PostgreSQL 16 schema and seed data (5 services, 3 stylists)
- FastAPI catalog, availability, booking, rescheduling and cancellation endpoints
- Salon timezone-aware availability calculation
- PostgreSQL exclusion constraint to prevent overlapping stylist bookings
- Idempotency key for appointment creation
- Outbox event on successful booking (for Sprint 3 n8n integration)
- Docker Compose environment

## 1. Prerequisites

- Docker Engine + Docker Compose v2
- `curl` or an API client
- Python 3.12 only if running the API outside Docker

## 2. Configure and start

```bash
cp .env.example .env
```

Replace `POSTGRES_PASSWORD`, `API_KEY` and `SETTINGS_ENCRYPTION_KEY` with long random
secrets. One installation serves many salons; see
[docs/accounts-and-admin.md](docs/accounts-and-admin.md#several-salons). Then:

```bash
docker compose up --build -d
docker compose ps
docker compose logs -f booking-api
```

API:
- Swagger: http://localhost:8000/docs
- Liveness: http://localhost:8000/health/live
- Readiness: http://localhost:8000/health/ready

The database init scripts run only when the PostgreSQL data volume is first created.
To re-run schema and seed from scratch (DELETES local POC DATA):

```bash
docker compose down -v
docker compose up --build -d
```

## 3. Verify seed data

```bash
curl http://localhost:8000/salons
curl -H "X-Salon-ID: SALON_ID_FROM_ABOVE" http://localhost:8000/services
curl -H "X-Salon-ID: SALON_ID_FROM_ABOVE" http://localhost:8000/stylists
```

Expected seed:
- Classic Haircut — 45 min + 10 min buffer — ₹500
- Hair Spa — 60 min + 10 min buffer — ₹1,200
- Facial — 60 min + 15 min buffer — ₹1,500
- Manicure — 45 min + 5 min buffer — ₹700
- Head Massage — 30 min + 5 min buffer — ₹400
- Stylists: Priya Sharma, Neha Verma, Rohan Mehta

## 4. Check availability

Use the UUIDs returned by `/services`. Example:

```bash
curl --get "http://localhost:8000/availability" \
  --data-urlencode "date=2026-12-14" \
  --data-urlencode "service_ids=<HAIRCUT_UUID>"
```

You can pass multiple `service_ids` query parameters:

```bash
curl --get "http://localhost:8000/availability" \
  --data-urlencode "date=2026-12-14" \
  --data-urlencode "service_ids=<HAIRCUT_UUID>" \
  --data-urlencode "service_ids=<SPA_UUID>"
```

The API uses the salon timezone (`Asia/Kolkata` by default), 30-minute slot increments, the stylist's working hours, service capability, existing bookings, and staff leave. Availability is a snapshot; booking always validates again.

## 5. Create a booking

Booking endpoints require `X-API-Key`, and `X-Salon-ID` to name the salon. Replace the placeholders with actual IDs:

```bash
curl -X POST "http://localhost:8000/appointments" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: YOUR_API_KEY_FROM_ENV" \
  -H "X-Salon-ID: YOUR_SALON_ID" \
  -d '{
    "customer_name": "Amit",
    "customer_phone": "+919876543210",
    "customer_email": "amit@example.com",
    "service_ids": ["<HAIRCUT_UUID>"],
    "stylist_id": "<PRIYA_UUID>",
    "start_at": "2026-12-14T10:00:00+05:30",
    "idempotency_key": "web-session-123-booking-001"
  }'
```

`start_at` must include a timezone offset. The API stores timestamps as `TIMESTAMPTZ` in UTC. A successful booking creates an `APPOINTMENT_CONFIRMED` row in `outbox_events`.

## 6. Reschedule and cancel

```bash
curl -X PATCH "http://localhost:8000/appointments/<APPOINTMENT_UUID>/reschedule" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: YOUR_API_KEY_FROM_ENV" \
  -H "X-Salon-ID: YOUR_SALON_ID" \
  -d '{"new_start_at":"2026-12-14T11:00:00+05:30"}'
```

```bash
curl -X POST "http://localhost:8000/appointments/<APPOINTMENT_UUID>/cancel" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: YOUR_API_KEY_FROM_ENV" \
  -H "X-Salon-ID: YOUR_SALON_ID" \
  -d '{"reason":"Customer requested cancellation"}'
```

## 7. Run API locally (optional)

From `backend/booking-api`:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL='postgresql+psycopg://salon_user:YOUR_PASSWORD@localhost:5432/salon_db'
export API_KEY='your-long-api-key'
uvicorn app.main:app --reload
```

If PostgreSQL is in Compose and the API runs on the host, publish the PostgreSQL port by uncommenting the `ports` section in `docker-compose.yml`.

## 8. Important POC boundaries / production hardening

This is runnable starter code, not a production-ready public booking service.

Before public use:
1. Replace the shared API key with OAuth2/JWT and customer-level authorization. The current API key is service authentication, not customer identity.
2. Protect GET appointment details, cancellation and rescheduling with ownership checks.
3. Add rate limiting, request size limits, HTTPS, secrets management and audit history.
4. Add migration management (Alembic); the SQL init scripts are for first-time local bootstrap.
5. Add integration tests, observability, backups and restore testing.
6. Add outbox worker/dispatcher and retry processing in Sprint 3.
7. Add external Google Calendar busy-time reconciliation in the availability service.
8. Review privacy, retention and consent for customer contact information.

Concurrency note: the application performs a friendly pre-check, but PostgreSQL's exclusion constraint is the final protection against two concurrent bookings for the same stylist/time range.

## 9. Sprint 1 completion checklist

- [ ] PostgreSQL starts and becomes healthy
- [ ] Schema and seed scripts run on a fresh volume
- [ ] `/services` returns 5 services
- [ ] `/stylists` returns 3 stylists
- [ ] `/availability` returns eligible slots
- [ ] Booking succeeds with valid API key and service/stylist IDs
- [ ] Overlapping booking is rejected with HTTP 409
- [ ] Repeated idempotency key does not create a second appointment
- [ ] Rescheduling validates schedule and conflicts
- [ ] Cancellation releases the stylist's slot
- [ ] Booking creates an outbox event


## Sprint 4.1 — Reliable booking confirmation

Sprint 4.1 adds persisted, thread-bound pending booking actions with:
- Immutable booking payload and SHA-256 integrity hash
- Random single-use confirmation token (only its hash is stored)
- Five-minute expiry
- Conversation-thread binding
- Backend validation before execution
- Unique idempotency key per pending action
- Duplicate confirmation returns the existing appointment
- AI agent no longer exposes direct booking/reschedule/cancel MCP tools

### Upgrade an existing database

Do not remove the Docker volume. Apply the migration once:

```powershell
Get-Content -Raw database/migrations/004_sprint4_1_pending_actions.sql | docker compose exec -T postgres psql -U salon_user -d salon_db
```

### Rebuild services

```powershell
docker compose up -d --build booking-api mcp-server ai-agent
docker compose ps
docker compose logs -f booking-api mcp-server ai-agent
```

See `backend/booking-api/README-sprint4.1.md` for lifecycle details and test scenarios.


## Sprint 4.2 – Appointment lifecycle

Sprint 4.2 adds thread-bound pending reschedule and cancellation actions. Apply `database/migrations/005_sprint4_2_appointment_lifecycle.sql` to existing Sprint 4.1 databases, rebuild `booking-api`, `mcp-server`, and `ai-agent`, and see `backend/booking-api/README-sprint4.2.md` for integration test setup. Tests require a dedicated disposable PostgreSQL database configured with `TEST_DATABASE_URL`; they drop and recreate its tables. Never use your normal application database for the test suite.


## Persistent state and replicas

Agent conversations are stored in PostgreSQL and rate limits in Redis. See `docs/persistent-state.md` for upgrade steps, running replicas and open items.

## Customer accounts and admin dashboard

See [docs/accounts-and-admin.md](docs/accounts-and-admin.md).
