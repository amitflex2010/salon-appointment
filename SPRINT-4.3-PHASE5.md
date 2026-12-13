# Sprint 4.3 – Phase 5: End-to-End Reliability, Failure Injection and Load Testing

## Scope delivered

- PostgreSQL concurrency integration tests for competing bookings on the same stylist/time slot.
- PostgreSQL concurrency integration tests for concurrent requests sharing one idempotency key.
- Locust read-heavy load profile for catalog and availability endpoints.
- Optional LLM-backed `/chat` load profile (explicit opt-in because it can incur provider charges).
- Controlled Docker Compose failure-injection script for MCP and Booking API outages.
- Locust CSV summary utility and test-report template.

## Safety

1. Run database concurrency tests only against a dedicated disposable PostgreSQL database via `TEST_DATABASE_URL`.
2. Never point Locust at production. Start with local Docker Compose and a low user count.
3. The default Locust profile performs reads only. It does not create, reschedule, or cancel appointments.
4. The chat profile invokes the configured LLM and may incur API charges. Enable it only deliberately with `LOAD_TEST_CHAT=true` and `LOAD_TEST_API_KEY`.
5. Failure injection stops only the named application container. It does not delete volumes or touch PostgreSQL data. Restore services immediately after each test.

## 1. PostgreSQL concurrency tests

From `backend/booking-api` in PowerShell, activate the same test virtual environment used for Sprint 4.2:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://salon_test_user:<TEST_DB_PASSWORD>@127.0.0.1:5433/salon_test_db"
$env:API_KEY = "<TEST_API_KEY>"
python -m pytest tests/test_concurrency.py -v
```

Expected guarantees:

- Two different booking requests racing for the same stylist and time: exactly one succeeds and one receives a domain-level HTTP-independent 409 outcome; exactly one active appointment exists.
- Eight concurrent requests with the same idempotency key and same payload: all return the same appointment ID; exactly one appointment row exists.

The tests use independent SQLAlchemy sessions and threads against PostgreSQL. SQLite is not a substitute because the GiST exclusion constraint is PostgreSQL-specific.

Run the complete booking API suite afterwards:

```powershell
python -m pytest tests -v
```

## 2. Install and run Locust

From the project root:

```powershell
python -m pip install -r backend/load-testing/requirements.txt
New-Item -ItemType Directory -Force .\reports | Out-Null
```

For a capacity run, Locust users share the same source IP, so the current per-IP rate limiter will intentionally throttle them. Temporarily raise the limits in your **local POC `.env` only** (do not do this on production), then rebuild Booking API:

```env
RATE_LIMIT_PER_MINUTE=10000
MUTATION_RATE_LIMIT_PER_MINUTE=10000
```

```powershell
docker compose up -d --build booking-api
```

Run the separate rate-limit check with the normal configured limit (e.g. 60/min) after the capacity run. Restore your normal values in `.env` and rebuild the service when finished.

Start with a small read-only load against Booking API:

```powershell
locust -f backend/load-testing/locustfile.py --host http://localhost:8000 --users 10 --spawn-rate 2 --run-time 1m --headless --csv reports/booking-smoke
```

Then increase gradually, for example 25 and 50 users:

```powershell
locust -f backend/load-testing/locustfile.py --host http://localhost:8000 --users 50 --spawn-rate 5 --run-time 3m --headless --csv reports/booking-50-users
```

This default profile calls only `GET /services`, `GET /stylists` and `GET /availability`.

### Optional AI Agent chat load

This calls the LLM for each chat task and may incur provider charges. Use a test key and a small profile first. The chat rate limit is also per source IP, so temporarily raise `CHAT_RATE_LIMIT_PER_MINUTE` in the local POC `.env` for a capacity run, then restore it afterwards:

```env
CHAT_RATE_LIMIT_PER_MINUTE=1000
```

```powershell
$env:LOAD_TEST_CHAT = "true"
$env:LOAD_TEST_API_KEY = "<TEST_API_KEY>"
locust -f backend/load-testing/locustfile.py --host http://localhost:8002 --users 3 --spawn-rate 1 --run-time 1m --headless --csv reports/agent-chat-smoke
Remove-Item Env:LOAD_TEST_CHAT
Remove-Item Env:LOAD_TEST_API_KEY
```

## 3. Failure injection

Run from the project root. Keep a second terminal open for logs.

```powershell
.\scripts\failure-injection.ps1 status
.\scripts\failure-injection.ps1 mcp-down
```

While MCP is stopped, send a normal chat request and verify the agent returns a controlled dependency error (expected HTTP 503) rather than an unhandled traceback or false booking confirmation. Then restore:

```powershell
.\scripts\failure-injection.ps1 restore
```

Booking API outage:

```powershell
.\scripts\failure-injection.ps1 booking-api-down
```

Verify MCP tools report a bounded dependency failure and the agent does not claim a booking succeeded. Restore immediately:

```powershell
.\scripts\failure-injection.ps1 restore
```

Check logs:

```powershell
docker compose logs --since=5m booking-api mcp-server ai-agent
```

## 4. Summarize Locust results

```powershell
python backend/load-testing/analyze_locust_csv.py reports/booking-50-users_stats.csv
```

Record the following for each run:

- User count and spawn rate
- Total requests and failure count/rate
- Median, P95 and P99 response time
- Average requests/second
- CPU and memory for each container (`docker stats --no-stream`)
- Database CPU, active connections and connection errors

## 5. Exit criteria

- [ ] Both PostgreSQL concurrency tests pass.
- [ ] Full Booking API test suite passes.
- [ ] 10-user read smoke test has no unexpected 5xx responses.
- [ ] 25-user and 50-user runs are recorded; investigate all unexpected 429/5xx responses.
- [ ] MCP outage produces a controlled dependency error and no false success claim.
- [ ] Booking API outage produces a controlled dependency error and no false success claim.
- [ ] All services recover after restore; health checks return healthy.
- [ ] No duplicate appointments are created in the concurrency tests.
- [ ] Locust metrics and container/database resource observations are recorded.

## Test report template

| Run | Target | Users | Duration | Requests | Failures | Median ms | P95 ms | P99 ms | Avg RPS | Notes |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Smoke | Booking API | 10 | 1m | | | | | | | |
| Load | Booking API | 25 | 3m | | | | | | | |
| Load | Booking API | 50 | 3m | | | | | | | |
| Failure | MCP outage | n/a | | | | | | | | |
| Failure | Booking API outage | n/a | | | | | | | | |

## Important interpretation

This phase supplies the repeatable tests and runbook. The actual peak throughput, latency percentiles, and outage recovery time must be measured in the user's Docker environment; they cannot be honestly declared from isolated code checks alone. Passing this phase's tests is a POC reliability milestone, not by itself a production-readiness certification.
