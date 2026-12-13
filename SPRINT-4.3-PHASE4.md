# Sprint 4.3 – Phase 4: Rate Limiting, Structured Observability and API Protection

## Delivered

- Per-process sliding-window rate limiting on Booking API and AI Agent.
- Separate lower limit for mutation requests and `/chat` turns.
- `429` responses include `Retry-After`, a stable error code, and correlation ID.
- Request body size guard using `Content-Length` (default 1 MiB).
- Correlation ID validation/generation and propagation through response headers.
- JSON request logs with timestamp, severity, method, path, status, duration, client IP, and correlation ID. Request bodies, API keys, phone numbers, and query strings are deliberately not logged.
- Baseline security response headers: `X-Content-Type-Options`, `X-Frame-Options`, and `Referrer-Policy`.
- CORS allows and exposes correlation and retry headers.
- AI Agent API key comparison uses constant-time comparison.

## Configuration

Set in `.env` (defaults shown):

```dotenv
RATE_LIMIT_PER_MINUTE=60
MUTATION_RATE_LIMIT_PER_MINUTE=20
CHAT_RATE_LIMIT_PER_MINUTE=15
MAX_REQUEST_BODY_BYTES=1048576
```

Booking API uses `RATE_LIMIT_PER_MINUTE`, `MUTATION_RATE_LIMIT_PER_MINUTE`, and `MAX_REQUEST_BODY_BYTES`.
AI Agent uses `RATE_LIMIT_PER_MINUTE`, `CHAT_RATE_LIMIT_PER_MINUTE`, and `MAX_REQUEST_BODY_BYTES`.

## Apply

Overlay this patch on the existing project. Keep your local `.env`, database volume, and Docker data. Rebuild:

```powershell
docker compose up -d --build booking-api ai-agent
```

Inspect JSON logs:

```powershell
docker compose logs -f --tail=100 booking-api ai-agent
```

## Test

Booking API:

```powershell
cd backend\booking-api
python -m pip install -r requirements-test.txt
python -m pytest tests -v
```

AI Agent:

```powershell
cd ..\ai-agent
python -m pip install -r tests\requirements-test.txt
$env:PYTHONPATH = "."
python -m pytest tests -v
```

## Operational limitations

- The limiter is in-memory and per process. It is appropriate for the current single-container POC; it is not a shared/global quota across replicas or restarts. Use Redis-backed rate limiting or an API gateway/WAF for multi-replica production.
- Client IP uses the direct ASGI connection address. Do not trust `X-Forwarded-For` from arbitrary clients. If deployed behind a reverse proxy/load balancer, configure trusted proxy handling at the edge and only accept forwarded addresses from that trusted hop.
- Body-size enforcement currently uses `Content-Length`; enforce a hard body limit at the ingress/API gateway as well for chunked requests.
- These protections do not replace HTTPS, secret rotation, JWT/OAuth with customer-level authorization, network segmentation, or a managed WAF.
