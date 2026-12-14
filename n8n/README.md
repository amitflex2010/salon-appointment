# n8n workflows

n8n handles external side effects only. It calls the Booking API's internal
endpoints and never touches PostgreSQL. It is exposed on `127.0.0.1:5678` only.

| Workflow | What it does |
|---|---|
| `workflows/01-google-calendar-sync.json` | Creates, moves and removes Google Calendar events |
| `workflows/02-email-notifications.json` | Sends confirmation, change, cancellation and reminder emails |

Both poll every minute.

## Credentials

| Name | Type | Used by |
|---|---|---|
| `Salon Booking API Header Auth` | HTTP Header Auth: name `X-API-Key`, value `API_KEY` from `.env` | both |
| `Google Calendar account` | Google Calendar OAuth2 API | calendar |
| `Salon SMTP` | SMTP | email |

Never put the API key into a node parameter or an exported file.

## Google Calendar setup

1. Open the `Google Calendar account` credential and check it shows the account
   as connected. If your Google Cloud consent screen is in **Testing** status,
   Google expires the sign-in after 7 days; publish the app to avoid that.
2. **Workflows → Import from File** → `01-google-calendar-sync.json`.
3. Check that every HTTP Request node has its credential selected: the Google one
   on *Update Event*, *Insert Event* and *Delete Event*, the header one on
   *Claim Events*, *Mark Complete* and *Mark Retry*.
4. Activate the workflow.

Each salon has one calendar, set on its Settings screen or by the super admin. To
connect it, share that calendar with the Google account above with **Make changes
to events**, then paste its Calendar ID. Events name the salon, services, customer
and stylist, and include the phone number, so share the calendar accordingly. A
salon with no calendar is not synced; nothing is written to the shared account's
own calendar. Set `SHARED_CALENDAR_ACCOUNT` in `.env` to have that ID refused.

Events already queued are synced on the first run. Appointments that have
already ended are skipped.

### How it works

`POST /internal/outbox/claim` returns, with each event, a `calendar` instruction
built from the appointment's **current** state: `upsert`, `delete` or `skip`.
The Google event ID is the appointment ID without hyphens, so repeats and
out-of-order delivery converge on one event. Failures call `/retry`, which backs
off from 30 seconds up to an hour. Without a working credential, events keep
retrying and nothing is lost.

## Email setup

1. Create the `Salon SMTP` and header credentials.
2. Import `02-email-notifications.json` and select the credentials once, then run
   `python scripts/configure_email.py`. All salons send from `SMTP_FROM`'s address,
   each under its own sender name and with its own reply-to.

To try it without a real mail server, run `docker compose --profile mail up -d mailpit`,
use host `mailpit`, port `1025`, no TLS, and read mail at http://localhost:8025.

