# Customer accounts, salon management and testing (5.3 to 5.7)

## Upgrade an existing installation

Back up first, then rebuild. The booking API now migrates the database itself
when it starts (Alembic), so there are no SQL files to run by hand. An
installation older than 5.4 must have `007` and `008` applied first.

```powershell
docker compose exec -T postgres pg_dump -U salon_user -d salon_db -Fc -f /tmp/salon.dump
docker compose cp postgres:/tmp/salon.dump ./salon-before-upgrade.dump
docker compose up -d --build booking-api web
docker compose exec booking-api python -m app.create_admin owner
```

- Customer chat and "My account": http://localhost:3000
- Admin dashboard: http://localhost:3001 (this computer only)

The email workflow in n8n must be published: it also delivers verification codes,
so a code can take up to a minute to arrive.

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
- Reset a password by running `app.create_admin` again with the same username.
- Scripts can use `ADMIN_API_KEY` in the `X-Admin-Key` header.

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
- Behind the web proxy, all visitors share one rate limit on `/account`. Code
  requests are also limited per email, so someone can delay another's code.
- Conversation checkpoints still hold names and phone numbers, and "Delete my
  data" does not reach them. They need a retention job.
- Marketing consent is recorded but nothing sends offers.
