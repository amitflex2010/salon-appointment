# Customer accounts, salon management and testing (5.3 to 5.7)

## Upgrade an existing installation

Back up first. The booking API migrates the database itself when it starts.

1. Add `SETTINGS_ENCRYPTION_KEY` to `.env` (a long random value; keep a copy).
2. Keep `OPENAI_API_KEY` in `.env` for this one start, so it becomes your first salon's key.

```powershell
docker compose exec -T postgres pg_dump -U salon_user -d salon_db -Fc -f /tmp/salon.dump
docker compose cp postgres:/tmp/salon.dump ./salon-before-upgrade.dump
docker compose up -d --build booking-api mcp-server ai-agent web
docker compose exec booking-api python -m app.create_admin superadmin
python scripts/configure_email.py
```

- Your salon, its bookings and its staff logins become the first salon.
- **Calendar:** set the salon's Calendar ID under Settings. Until then nothing is
  copied to Google, including changes to bookings made earlier.
- `configure_email.py` republishes the email workflow with per-salon sender names.
- Open chat and admin sessions end; people sign in again.

- Customer chat and "My account": http://localhost:3000
- Admin dashboard and super admin: http://localhost:3001 (this computer only)

The email workflow in n8n must be published: it also delivers verification codes,
so a code can take up to a minute to arrive.

## Several salons

One installation serves many salons at one address. Customers pick a salon on the
chat page; staff pick it when signing in.

**Super admin** (choose "Platform (super admin)" at sign-in; create the first one
with `app.create_admin`, and reset its password the same way):

- adds, edits and deactivates salons: name, timezone, currency, slot length;
- sets each salon's sender name, reply-to address, calendar, OpenAI key and model,
  and per-minute limits;
- creates, resets and removes staff logins. A temporary password is shown once and
  must be changed at first sign-in.

A salon without an OpenAI key has its chat switched off. A deactivated salon is
closed to customers and staff; emails already queued are still sent.

**How salons are kept apart.** Every table carries `salon_id`, and PostgreSQL
row-level security limits each request to one salon; a request that names no salon
sees no salon data. The salon comes from the signed sign-in or session token. The
chat model never chooses it: the agent sends it to the tool server as a header.

The super admin's sign-in cannot open customers or bookings. Because that account
issues staff passwords, it could create a login for itself; this appears in the
salon's Activity. `ADMIN_API_KEY`, if set, can read any salon.

**Shared by all salons:** one email account, one Google account for calendars, and
one phone country code (`DEFAULT_COUNTRY_CODE`).

## Real email

Add the `SMTP_` lines from `.env.example` to `.env`, then run:

```powershell
python scripts/configure_email.py
```

For Gmail use an app password, which needs 2-Step Verification. The script
stores it in n8n, publishes the email workflow and restarts n8n.

Each email is marked as being sent before it goes to the mail server. If n8n
stops before reporting back, the row becomes `UNCONFIRMED` and is not sent
again, so an email can in rare cases be missed but not sent twice. To list them:

```sql
SELECT kind, recipient, send_started_at FROM notifications WHERE status = 'UNCONFIRMED';
```

## My account

- A customer enters the phone and email used to book, then a 6-digit code sent
  to that email. The code lasts 10 minutes and the sign-in 30 minutes.
- It shows only bookings made with that email. Bookings made without an email
  stay reachable by booking reference and phone number in the chat.
- Deleting data removes the personal details tied to that email. Appointment
  times and amounts remain for reports. Upcoming bookings must be cancelled first.
- Appointment emails now go only to the address given for that booking, no
  longer to an older address stored under the same phone number.

## Admin dashboard

- Changing hours, skills, leave or holidays never removes a booking. Bookings
  that no longer fit are listed so the salon can contact the customer.
- Cancelling from the dashboard tells the customer by email and updates the
  calendar, even inside the customer's notice period.
- Staff passwords are reset by the super admin.
- Scripts can use `ADMIN_API_KEY` in the `X-Admin-Key` header, with the salon in `X-Salon-ID`.

## Tests

| What | Command |
|---|---|
| Full customer and staff journeys (stand-in model, no cost) | `python scripts/e2e.py` |
| Booking API, needs a disposable `TEST_DATABASE_URL` | `python -m pytest tests` in `backend/booking-api` |
| Real-model evaluation, costs money | `backend/ai-agent/evals/chat_eval.py` |
| Capacity load test | start with `docker-compose.load.yml`, then Locust |

## Before this faces the internet

- Set a separate `TOKEN_SECRET`; unset, the agent's API key can forge sign-ins.
- Put HTTPS in front, and keep the dashboard off the public network.
- Anything holding `API_KEY` (agent, tool server, n8n) can read salons' OpenAI keys.
- Behind the web proxy, all visitors share one rate limit on `/account`. Code
  requests are also limited per email, so someone can delay another's code.
- Conversation checkpoints still hold names and phone numbers, and "Delete my
  data" does not reach them. They need a retention job.
- Marketing consent is recorded but nothing sends offers.
