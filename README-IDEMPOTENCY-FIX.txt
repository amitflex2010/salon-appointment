Sprint 4.3 concurrency/idempotency fix

Overlay app/services.py into backend/booking-api/app/services.py.

Root cause: create_appointment used SELECT-then-INSERT for Customer. Since
customers.phone is UNIQUE, simultaneous requests with the same phone could
collide before the appointment/idempotency row existed. The old IntegrityError
handler then found no appointment for the idempotency key and returned 409.

Fix: use PostgreSQL INSERT .. ON CONFLICT (phone) DO UPDATE .. RETURNING id
for an atomic customer upsert. The appointment idempotency unique constraint
and stylist/time exclusion constraint remain in place. Payload comparison now
also checks customer name and a supplied email.

Run from backend/booking-api against the dedicated salon_test_db:
  python -m pytest tests/test_concurrency.py -v
  python -m pytest tests -v

Requires SQLAlchemy PostgreSQL dialect and PostgreSQL (already used by this app).
Do not run concurrency integration tests against production.
