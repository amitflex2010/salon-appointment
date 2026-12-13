# Persistent state and multiple replicas

## What is stored where

| Data | Store | Notes |
|---|---|---|
| Conversation history (LangGraph checkpoints) | PostgreSQL, schema `agent_state` | Created automatically at agent startup |
| One-turn-per-conversation lock | PostgreSQL advisory lock | Released automatically if a replica dies |
| Rate-limit counters (ai-agent, booking-api) | Redis | Not persisted; short-lived |

## Behaviour

- Any replica can serve any conversation. A second message for a conversation
  that is still being processed gets HTTP 409 `THREAD_BUSY`.
- If a turn is cut off during a tool call, the next turn records that call's
  outcome as unknown so the conversation stays usable and the agent verifies
  state instead of repeating a change.
- If Redis is unreachable, each process limits on its own, so the effective
  limit is multiplied by the number of replicas until Redis returns.
- If PostgreSQL is unreachable, chat fails with 503 and `/health/ready` reports it.

## Upgrade an existing installation

```powershell
docker compose up -d --build booking-api ai-agent
```

No migration or volume reset is needed. Conversations held in the old
in-memory store are lost at this restart.

## Run two agent replicas

```powershell
$env:AI_AGENT_PORTS = "8002-8003"
docker compose up -d --scale ai-agent=2
```

Each replica gets its own port. A single public address needs a load balancer,
which is not included. Behind one, the rate limiter would see the balancer's IP,
so trusted-proxy handling would be needed first.

## Evaluation: Redis for conversation or session caching

**Recommendation: do not add it now.**

- Reading a conversation from PostgreSQL took a median 2.2 ms at 10 turns and
  3.5 ms at 50 turns (p95 4.4 ms), measured locally on an idle stack with
  short synthetic messages. An LLM call takes far longer.
- A cache would need invalidation across replicas, and a stale history could
  make the agent repeat a change.
- The Redis LangGraph checkpointer needs Redis with JSON and search support,
  and would make Redis a durable store that needs persistence and backups.

Revisit if checkpoint reads show up in latency traces or database load.

## Open items before production

- **Sensitive data:** checkpoints hold customer names, phone numbers and
  confirmation tokens in plain text. (The booking tables store only token hashes.)
- **Retention:** checkpoints are never deleted. Add a scheduled cleanup.
- **Database privileges:** the agent connects with the main database account.
  Give it a role limited to the `agent_state` schema.
- **History size:** the whole conversation is sent to the model each turn.
  Add trimming or summarising.
