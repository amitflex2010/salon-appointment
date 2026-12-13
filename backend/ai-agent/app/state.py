"""Shared conversation state for the AI Agent.

With AGENT_DATABASE_URL set, LangGraph checkpoints and per-thread locks live in
PostgreSQL, so any replica can serve any conversation. Without it, state is held
in this process only (unit tests and single-process local runs).
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from .config import settings

logger = logging.getLogger("salon.ai_agent.state")

SCHEMA = "agent_state"
# Arbitrary constant naming the "checkpoint tables are being migrated" lock.
_SETUP_LOCK_ID = 7_310_551_001

_checkpoint_pool = None
_lock_pool = None
_memory_saver = None
_local_busy: set[str] = set()


class ThreadBusyError(Exception):
    """Another request is already running a turn for this conversation."""


async def open_state() -> None:
    global _checkpoint_pool, _lock_pool
    if not settings.agent_database_url:
        logger.warning("AGENT_DATABASE_URL is not set; conversation state is in-memory and not shared")
        return

    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    def make_pool(max_size: int, **extra):
        return AsyncConnectionPool(
            settings.agent_database_url,
            min_size=1,
            max_size=max_size,
            open=False,
            timeout=settings.agent_db_timeout_seconds,
            # Discard connections broken by a PostgreSQL restart before handing them out.
            check=AsyncConnectionPool.check_connection,
            kwargs={"autocommit": True, "prepare_threshold": 0, **extra},
        )

    _checkpoint_pool = make_pool(
        settings.agent_db_pool_size,
        row_factory=dict_row,
        options=f"-c search_path={SCHEMA}",
    )
    # A turn holds its lock connection until it finishes, so locks use a separate
    # pool and can never starve checkpoint reads and writes.
    _lock_pool = make_pool(settings.agent_max_concurrent_turns)
    await _checkpoint_pool.open(wait=True, timeout=30)
    await _lock_pool.open(wait=True, timeout=30)
    await _setup_schema()


async def _setup_schema() -> None:
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    async with _lock_pool.connection() as conn:
        # Poll instead of blocking in pg_advisory_lock(): the migrations use
        # CREATE INDEX CONCURRENTLY, which would deadlock against a replica
        # that is waiting inside an open statement.
        while True:
            cursor = await conn.execute("SELECT pg_try_advisory_lock(%s)", (_SETUP_LOCK_ID,))
            if (await cursor.fetchone())[0]:
                break
            await asyncio.sleep(0.5)
        try:
            await conn.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
            await AsyncPostgresSaver(_checkpoint_pool).setup()
        finally:
            await conn.execute("SELECT pg_advisory_unlock(%s)", (_SETUP_LOCK_ID,))


async def close_state() -> None:
    global _checkpoint_pool, _lock_pool
    for pool in (_checkpoint_pool, _lock_pool):
        if pool is not None:
            await pool.close()
    _checkpoint_pool = _lock_pool = None


def get_checkpointer():
    global _memory_saver
    if _checkpoint_pool is not None:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        # One saver per turn: a saver serialises its own calls behind a lock.
        return AsyncPostgresSaver(_checkpoint_pool)
    if _memory_saver is None:
        from langgraph.checkpoint.memory import MemorySaver

        _memory_saver = MemorySaver()
    return _memory_saver


@asynccontextmanager
async def thread_lock(thread_id: str):
    """Allow one in-flight turn per conversation across all replicas.

    The PostgreSQL advisory lock belongs to the connection, so it is released
    automatically if this replica dies mid-turn.
    """
    if _lock_pool is None:
        if thread_id in _local_busy:
            raise ThreadBusyError(thread_id)
        _local_busy.add(thread_id)
        try:
            yield
        finally:
            _local_busy.discard(thread_id)
        return

    async with _lock_pool.connection() as conn:
        cursor = await conn.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", (thread_id,)
        )
        if not (await cursor.fetchone())[0]:
            raise ThreadBusyError(thread_id)
        try:
            yield
        finally:
            try:
                await conn.execute(
                    "SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (thread_id,)
                )
            except BaseException:
                # Never return a connection to the pool while it may hold the lock.
                await conn.close()
                raise


async def database_ready() -> bool:
    if _checkpoint_pool is None:
        return not settings.agent_database_url
    try:
        async with _checkpoint_pool.connection(timeout=3) as conn:
            await conn.execute("SELECT 1")
        return True
    except Exception:
        logger.warning("State database readiness check failed")
        return False
