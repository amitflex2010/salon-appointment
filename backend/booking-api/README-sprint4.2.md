# Sprint 4.2 – Reschedule, Cancellation and Lifecycle Integration Tests

## Behaviour

Reschedule and cancellation now use the same explicit-approval pattern as booking:

1. Prepare the action (`/pending-actions/reschedule` or `/pending-actions/cancellation`).
2. Display the returned appointment/change summary and ask the customer to approve.
3. Confirm using `/pending-actions/{action_id}/confirm-change` with the same `thread_id` and confirmation token.
4. Reject using the existing `/pending-actions/{action_id}/reject` endpoint.

The token is hashed at rest, bound to the conversation thread, expires after five minutes, and the payload is integrity checked. Existing direct mutation APIs remain for trusted internal integrations; the conversational agent must use pending-action tools only.

## Database migration

Apply once to an existing Sprint 4.1 database:

```powershell
Get-Content -Raw database/migrations/005_sprint4_2_appointment_lifecycle.sql | docker compose exec -T postgres psql -U salon_user -d salon_db
```

Do not delete the PostgreSQL volume.

## Integration tests

Tests run against a **dedicated disposable PostgreSQL database**. They drop and recreate tables, seed salon catalog/schedules, and drop tables at the end. Never point `TEST_DATABASE_URL` at the development, staging, or production database.

From `backend/booking-api` in PowerShell:

```powershell
python -m venv .venv-test
.\.venv-test\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-test.txt
$env:TEST_DATABASE_URL = "postgresql+psycopg://test_user:test_password@localhost:5432/salon_test_db"
python -m pytest -v
```

Create `salon_test_db` and a dedicated `test_user` first. Use the same PostgreSQL major version as the application. The suite covers booking prepare/confirm/replay, reschedule prepare/confirm, cancellation prepare/confirm, cross-thread confirmation rejection, invalid-token rejection, and rejection followed by attempted confirmation.

## API endpoints

- `POST /pending-actions/reschedule`
- `POST /pending-actions/cancellation`
- `POST /pending-actions/{action_id}/confirm-change`
- Existing `POST /pending-actions/{action_id}/reject` works for all pending action types.
