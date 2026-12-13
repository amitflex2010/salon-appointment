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

Events go to each stylist's `stylists.google_calendar_id`, or to the connected
account's primary calendar when that is empty. They include the customer's name
and phone number, so share those calendars accordingly.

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
2. Import `02-email-notifications.json`, select the credentials, set the From
   address and activate it.

To try it without a real mail server, run `docker compose --profile mail up -d mailpit`,
use host `mailpit`, port `1025`, no TLS, and read mail at http://localhost:8025.

This workflow has not yet been run end to end. Delivery is at least once.
