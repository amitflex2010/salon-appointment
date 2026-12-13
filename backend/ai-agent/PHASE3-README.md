# Sprint 4.3 — Phase 3: LangGraph Agent Resilience

## Scope
- Bounded MCP tool discovery, LLM request and complete agent-turn timeouts.
- Disable hidden ChatOpenAI retries for tool-using turns to avoid replaying mutations.
- Classify MCP/provider dependency failures and return sanitized 503 responses.
- Return 504 on bounded execution timeout. Confirmation-turn timeout is marked `outcome_unknown=true`.
- Add caller-propagated or server-generated `X-Correlation-ID` to response headers, response body and logs.
- Strengthen agent instructions for tool failures, uncertain mutation outcomes and conversation continuity.
- Keep the existing in-process LangGraph `MemorySaver` thread checkpoint behavior.

## Configuration (optional)
Set in root `.env` to override defaults:

```dotenv
MCP_DISCOVERY_TIMEOUT_SECONDS=10
LLM_TIMEOUT_SECONDS=30
AGENT_TURN_TIMEOUT_SECONDS=90
```

The values are passed to the AI-agent container through `docker-compose.yml` if you add corresponding environment entries. Otherwise application defaults apply.

## Apply
Overlay the files in this patch onto the matching paths in the project. Do not replace `.env`, database files, Docker volumes or MCP/booking services.

Rebuild:

```powershell
docker compose up -d --build ai-agent
 docker compose logs --tail=100 ai-agent
```

## Tests
From `backend/ai-agent`:

```powershell
python -m pip install -r tests/requirements-test.txt
$env:PYTHONPATH = "."
python -m pytest tests -v
```

Tests mock the agent execution boundary and validate API failure mapping, correlation IDs and safety instructions. They do not call the real LLM or MCP server.

## Operational note
`MemorySaver` is process-local. It preserves checkpointed thread state across requests while the same agent process is running, but does not survive container restarts and is not shared across multiple replicas. Use a durable LangGraph checkpointer (for example PostgreSQL) before production or horizontal scaling.

A 504 on a confirmation turn is intentionally marked as an uncertain outcome. The client must not automatically resubmit the confirmation. Check appointment state first.
