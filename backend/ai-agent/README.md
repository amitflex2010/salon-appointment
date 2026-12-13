# Sprint 4 — LangGraph conversational booking agent

This service adds a LangGraph ReAct agent that discovers and invokes the existing
Salon MCP tools. It does not connect to PostgreSQL or duplicate booking rules.

## Architecture

Customer/client -> AI Agent (LangGraph) -> MCP Server -> FastAPI -> PostgreSQL
                                            |
                                            +-> n8n outbox automation -> Google Calendar

The agent uses the same MCP tools that can later be consumed by n8n or another
MCP-compatible client. The agent container talks to `http://mcp-server:8001/mcp`.

## Configuration

Add these values to the project root `.env`:

```dotenv
OPENAI_API_KEY=replace-with-your-provider-key
OPENAI_BASE_URL=
LLM_MODEL=gpt-4o-mini
LLM_TEMPERATURE=0.1
```

The agent API authenticates with the existing `API_KEY` value from the root `.env`. The default model is OpenAI-compatible. `OPENAI_BASE_URL` can point to an
OpenAI-compatible endpoint, for example a privately hosted model gateway. Keep
provider credentials out of source control.

## Start

From the project root:

```powershell
docker compose up --build -d ai-agent
docker compose ps
```

Agent health: `http://localhost:8002/health/live`

## Chat API

PowerShell example:

```powershell
$headers = @{ "X-API-Key" = "your-API_KEY-value" }
$body = @{
  thread_id = "salon-demo-session-001"
  message = "Show me the salon services and available stylists."
  confirm_action = $false
} | ConvertTo-Json

Invoke-RestMethod -Method Post `
  -Uri "http://localhost:8002/chat" `
  -Headers $headers `
  -ContentType "application/json" `
  -Body $body
```

Use the same `thread_id` for the same conversation. `MemorySaver` stores thread
state in process memory only; restarting the agent loses conversational state.

## Explicit confirmation gate

The `/chat` request defaults to `confirm_action=false`. In that mode, the agent
is not given the `book_appointment`, `reschedule_appointment`, or
`cancel_appointment` tools. It can gather information, check availability and
present a summary, but cannot execute those changes.

Only after the customer explicitly approves the exact summary, send the next
request with `confirm_action=true` and a clear confirmation message, for example:

```json
{
  "thread_id": "salon-demo-session-001",
  "message": "I confirm. Please book the appointment exactly as summarized.",
  "confirm_action": true
}
```

This is a POC guardrail, not a production-grade authorization design. In
production, replace the boolean with a short-lived, server-issued confirmation
token bound to the exact action, appointment details, customer identity and
conversation/thread. Do not let an untrusted browser set this flag without
server-side verification.

## Available MCP tools

- `list_services`
- `list_stylists`
- `check_availability`
- `book_appointment` (only when confirmation gate is open)
- `get_appointment`
- `reschedule_appointment` (only when confirmation gate is open)
- `cancel_appointment` (only when confirmation gate is open)

## Notes

- The agent never reads or writes PostgreSQL directly.
- The FastAPI service remains the source of truth for pricing, schedule rules,
  availability, transaction handling and conflict prevention.
- Successful booking/reschedule/cancel operations create outbox events; Sprint 3
  n8n workflows process calendar side effects.
- The current API uses a shared POC API key. Add user authentication, tenant and
  customer authorization, rate limits, durable conversation storage, tracing,
  and human review/approval controls before public deployment.
