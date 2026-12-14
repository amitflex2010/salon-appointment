# Sprint 5 — Complete end-to-end booking experience

## Ground rules

- **The backend enforces business rules.** The prompt guides the conversation but
  is never the only guard.
- **Customers have no login.** An appointment is opened with its booking
  reference *and* the matching phone number. Listing everything for a phone
  number needs verified identity (OTP or login) and waits for that.
- **The agent never gets admin rights.** Management APIs use a separate
  `ADMIN_API_KEY`.

## Phases

### 5.1 Customer conversation experience

- Refuse past times; limit how far ahead bookings go.
- Offer the next free dates when the requested day is full.
- Give the agent a weekday calendar so "next Friday" resolves correctly.
- Normalize phone numbers so one customer is one record.
- A turn cannot both prepare and confirm a change.
- `/chat` returns the pending action, so a client can show a Confirm button.
- A short booking reference for every appointment.

Done when a customer can go from "I want a haircut" to a reference number.

### 5.2 Appointment management

- View an appointment by reference and phone.
- Reschedule and cancel by the same pair, with a readable before/after summary.
- Make confirming a change atomic.
- Refuse changes to appointments that have already started.

Done when a customer can view, move and cancel without knowing any internal ID.

### 5.3 Customer profile and history

- Identity verification (one-time code), which needs 5.4's delivery channel.
- Profile, past and upcoming bookings, preferred stylist and notes.
- Consent and data deletion; merge duplicate customer records.

### 5.4 Notifications and reminders

- Finish the n8n workflow: it has no complete or retry step, so claimed events
  are redelivered forever.
- Confirmation, reschedule and cancellation messages from the existing outbox.
- Reminder events scheduled by `due_at`, cancelled or moved with the appointment.
- Delivery log so a redelivered event does not send twice.

### 5.5 Salon management

- Admin API: services, stylists, skills, weekly schedules, leave.
- Salon holidays (new table) honoured by availability and booking.
- Report appointments affected by a schedule change instead of dropping them.
- Adopt Alembic, and fix the mismatch between ORM models and `schema.sql`.

### 5.6 Admin dashboard

- Day and week appointment view; mark completed or no-show.
- Customer search and history.
- Reports: bookings, revenue, utilisation, cancellations.
- Admin login with an audit trail.

### 5.7 End-to-end validation

- Scripted full journeys against the real Compose stack with a stub model.
- A small evaluation set run against the real model.
- Regression suite in CI; fix load testing so it measures capacity, not the rate limit.

## Order and dependencies

5.1 → 5.2 → 5.4 → 5.3 → 5.5 → 5.6, with 5.7 growing alongside each phase.
5.4 moves ahead of 5.3 because verifying a customer needs a way to message them.

## Decisions needed

| Decision | Needed by | Suggested default |
|---|---|---|
| Customer channel | 5.1 front end | **Decided:** React web chat (`frontend/`) |
| Notification provider | 5.4 | **Decided:** email through n8n first |
| Cancellation and reschedule notice period | 5.2 | None (`CHANGE_CUTOFF_MINUTES=0`) |
| Admin dashboard technology | 5.6 | **Decided:** small React app over the admin API |

## Status

| Phase | State |
|---|---|
| 5.1 | Backend and web chat done; journeys pass with `gpt-4o-mini` |
| 5.2 | Done; journeys pass with `gpt-4o-mini` |
| 5.4 | Email and calendar workflows run in n8n. Confirmation, reschedule and cancellation emails reach Mailpit (checked 14 December 2026). Calendar sync works with a real Google account. **Still to check: a reminder email, and delivery through a real mail provider** |
| 5.3 | Built: email-code sign-in, profile, history, preferences, data deletion. Duplicate records are merged by staff |
| 5.5 | Built: admin API for services, stylists, skills, hours, leave and holidays; affected bookings are reported; Alembic adopted |
| 5.6 | Built: dashboard with schedule, completed and no-show, customers, reports, sign-in and activity log |
| 5.7 | Full-stack journeys pass with a stand-in model; CI workflow written but **not yet run on GitHub**. **Still to do: run the real-model evaluation again, and a capacity load test** |

See [accounts-and-admin.md](accounts-and-admin.md) to upgrade and use 5.3 to 5.7.

## Upgrading to 5.1 and 5.2

Apply the migration **before** rebuilding; the new API needs the column.

```powershell
Get-Content -Raw database/migrations/007_sprint5_booking_reference.sql | docker compose exec -T postgres psql -U salon_user -d salon_db
docker compose up -d --build booking-api mcp-server ai-agent
```

Behaviour changes:

- `/chat` adds `pending_action`; `confirmation_required` is true only when one is waiting.
- A `confirm_action: true` turn can only confirm, not prepare.
- The reschedule and cancel tools take a booking reference and phone number.
- Appointments that have started can no longer be rescheduled or cancelled.
- Phone numbers are saved as `+<country><number>`. A customer saved earlier in
  another form gets a second record on their next booking (merge is in 5.3).

## Upgrading to 5.4 and the web chat

After the steps above:

```powershell
Get-Content -Raw database/migrations/008_sprint5_notifications.sql | docker compose exec -T postgres psql -U salon_user -d salon_db
docker compose up -d --build booking-api mcp-server ai-agent web
```

To send email, in n8n:

1. Create an **HTTP Header Auth** credential `Salon Booking API Header Auth`
   (`X-API-Key`) and an **SMTP** credential `Salon SMTP`.
2. Import `n8n/workflows/02-email-notifications.json`, select those credentials,
   set the From address and activate it.

To try it without a real mail server, run `docker compose --profile mail up -d mailpit`,
use host `mailpit`, port `1025`, no TLS, and read mail at http://localhost:8025.

Delivery is at least once: if n8n stops between sending and reporting back, the
message is sent again. The email address is whatever the customer typed and is
not verified.

## Model safety rules

The real model once reported a cancellation that never happened, so:

- Confirm and Decline run in code (`confirm_action`, `decline_action`). The model
  has no confirm or reject tool.
- Messages about a waiting, finished or failed change are written by code.
- `backend/ai-agent/evals/chat_eval.py` checks the journeys against the real
  model. Run it after changing the prompt or model, against a test installation.
