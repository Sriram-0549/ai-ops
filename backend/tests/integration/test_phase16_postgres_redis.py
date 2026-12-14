import os
import uuid

import pytest
from alembic.config import Config
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import command

POSTGRES_URL = os.getenv("TEST_POSTGRES_URL", "")
REDIS_URL = os.getenv("TEST_REDIS_URL", "")


async def test_live_postgresql_migrations_and_immutability_triggers(monkeypatch) -> None:
    if not POSTGRES_URL:
        pytest.skip("TEST_POSTGRES_URL not set; PostgreSQL 16 integration skipped locally.")

    from app.core.config import get_settings

    monkeypatch.setenv("DATABASE_URL", POSTGRES_URL)
    get_settings.cache_clear()
    try:
        cfg = Config("alembic.ini")
        command.upgrade(cfg, "head")
    finally:
        monkeypatch.delenv("DATABASE_URL", raising=False)
        get_settings.cache_clear()

    engine = create_async_engine(POSTGRES_URL)
    try:
        async with engine.begin() as conn:
            res = await conn.execute(
                text(
                    "SELECT tgname FROM pg_trigger "
                    "WHERE tgname IN ('trg_approval_decisions_immutable', "
                    "'trg_approval_history_events_immutable', 'trg_audit_records_immutable', "
                    "'trg_execution_audit_events_immutable')"
                )
            )
            triggers = {row[0] for row in res.all()}
            assert len(triggers) == 4

            # Verify audit_records rejects UPDATE/DELETE at DB trigger level
            ws_id = uuid.uuid4()
            with pytest.raises(DBAPIError):
                await conn.execute(
                    text("DELETE FROM audit_records WHERE workspace_id = :ws"),
                    {"ws": ws_id},
                )
    finally:
        await engine.dispose()


async def test_live_redis_rate_limiting() -> None:
    if not REDIS_URL:
        pytest.skip("TEST_REDIS_URL not set; Redis 7 integration skipped locally.")

    from app.core.config import Settings
    from app.core.exceptions import AppException
    from app.core.rate_limit import RateLimiter

    client = Redis.from_url(REDIS_URL, decode_responses=True)
    await client.ping()
    await client.close()

    limiter = RateLimiter(retry_cooldown_seconds=0.0)
    settings = Settings(
        nexus_env="development",
        redis_url=REDIS_URL,
        rate_limit_enabled=True,
    )
    key = f"rl:test:{uuid.uuid4().hex}"
    await limiter.check_limit(key, limit=2, window_seconds=60, settings=settings)
    await limiter.check_limit(key, limit=2, window_seconds=60, settings=settings)
    with pytest.raises(AppException) as exc:
        await limiter.check_limit(key, limit=2, window_seconds=60, settings=settings)
    assert exc.value.status_code == 429
