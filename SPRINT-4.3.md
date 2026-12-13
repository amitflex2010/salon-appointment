# Sprint 4.3 – Booking Concurrency Protection (Phase 1)

## Changes
- Added PostgreSQL GiST exclusion constraint metadata to the SQLAlchemy `Appointment` model.
- Added a unique idempotency-key constraint to ORM metadata.
- Added migration `006_sprint4_3_concurrency_guards.sql` for existing databases.
- Moved appointment creation's integrity handling around the complete transaction, including `flush()`.
- Concurrent duplicate requests with the same idempotency key now return the already-created appointment when the booking payload matches.
- Concurrent overlapping bookings for the same stylist are rejected by PostgreSQL, even if both requests passed the initial availability query.
- Added `btree_gist` extension setup to the integration-test database bootstrap.

## Apply migration (PowerShell)
From the project root, ensure the PostgreSQL service is running, then execute:

```powershell
Get-Content .\database\migrations\006_sprint4_3_concurrency_guards.sql | docker compose exec -T postgres psql -U salon_user -d salon_db
```

If your database name or PostgreSQL user differs, substitute the values from your local configuration. Do not delete the Docker volume.

## Verify
From `backend\booking-api` with the test virtual environment activated:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://salon_test_user:<PASSWORD>@127.0.0.1:5433/salon_test_db"
python -m pytest tests -v
```

Use your existing local test database credentials; do not commit them.

## Important
- The migration intentionally fails if existing active appointments overlap for the same stylist. Resolve those conflicting rows, then rerun the migration.
- The exclusion constraint uses half-open time ranges `[start, end)`, so one appointment may begin exactly when another ends.
- This is Phase 1 of Sprint 4.3. MCP/agent resilience, API rate limiting, correlation IDs, and broader failure-injection tests remain subsequent phases.
