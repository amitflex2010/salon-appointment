# Sprint 4.3 – Phase 2: MCP Resilience

## Scope

This phase hardens the MCP server's downstream HTTP communication with the Booking API. It does not change booking lifecycle endpoints or database schema.

## Implemented

- Separate connect, read, write and connection-pool timeouts.
- Configurable retry policy for read-only `GET` requests only.
- Retries transient HTTP responses (`429`, `502`, `503`, `504`), timeouts and connection errors, with bounded exponential backoff and jitter.
- Honors `Retry-After` when supplied, within the configured maximum delay.
- Never automatically retries mutations (`POST`, `PATCH`, etc.). A mutation timeout or connection failure returns `outcome_unknown=true` so the caller checks state instead of blindly repeating the operation.
- Consistent structured tool results include `error_code`, `retryable`, `outcome_unknown`, and `request_id`.
- Adds `X-Correlation-ID` and `X-Request-ID` to downstream Booking API calls.
- Adds agent instructions not to repeat mutations with an unknown outcome.
- Moves MCP startup to the end of `server.py`, ensuring all declared tools are registered before the server starts.
- Adds mocked HTTP client tests for retry behavior, mutation safety, and correlation headers.

## Configuration

These values are set in `docker-compose.yml`; override them in `.env` if needed:

| Variable | Default | Meaning |
|---|---:|---|
| `REQUEST_TIMEOUT_SECONDS` | `15` | Read/write timeout; connect and pool timeout are capped at 5 seconds |
| `BOOKING_API_MAX_GET_RETRIES` | `2` | Number of retries after the initial GET attempt |
| `BOOKING_API_RETRY_BACKOFF_SECONDS` | `0.25` | Initial exponential backoff |
| `BOOKING_API_MAX_RETRY_BACKOFF_SECONDS` | `2` | Maximum delay for each retry |

Only safe read-only GET calls are retried automatically. Mutation calls are deliberately not retried, even if the endpoint supports idempotency, because the MCP client cannot safely infer whether a timed-out request was committed.

## Apply the patch

Copy the files from this patch ZIP into the matching paths in your existing working project. It is a targeted overlay, not a replacement for the complete project. Keep your existing `.env`, database volume, migrations and any Sprint 4.3 Phase 1 changes.

Rebuild the MCP and AI agent containers:

```powershell
docker compose up -d --build mcp-server ai-agent
```

Check logs:

```powershell
docker compose logs --tail=100 mcp-server
docker compose logs --tail=100 ai-agent
```

Run MCP unit tests from `backend/mcp-server` (PowerShell):

```powershell
$env:BOOKING_API_KEY = "test-key"
$env:PYTHONPATH = "."
python -m pip install -r requirements-test.txt
python -m pytest tests -v
```

The MCP tests in the patch were run in an isolated environment: **10 passed**. They mock the HTTP client; they do not replace end-to-end verification against the running Booking API.

## Manual resilience checks

1. Stop `booking-api`, then call `list_services`. Expect a structured unavailable response after bounded GET retries.
2. Start `booking-api` again. `list_services` should recover without restarting MCP.
3. Temporarily make a GET return `503`, then `200`. Expect a successful result after retry.
4. Cause a mutation request to time out in a controlled test. Expect one attempt only and `outcome_unknown=true`; do not repeat it automatically.
5. Confirm `prepare_booking`, `prepare_reschedule`, `prepare_cancellation`, and confirmation tools appear in MCP tool discovery.

## Important behavior

A `request_id` identifies the MCP-to-Booking-API attempt sequence. The Booking API must also be updated to log/propagate `X-Correlation-ID` if end-to-end log correlation is required; that API-side logging enhancement is outside this phase's patch.
