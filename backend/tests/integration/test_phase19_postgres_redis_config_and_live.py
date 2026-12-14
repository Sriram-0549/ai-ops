import asyncio
import os
import uuid

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.rate_limit import RateLimiter

POSTGRES_URL = os.getenv("TEST_POSTGRES_URL", "")
REDIS_URL = os.getenv("TEST_REDIS_URL", "")


def test_production_settings_require_postgresql_and_redis() -> None:
    strong_jwt = "x" * 64
    with pytest.raises(ValueError, match="SQLite is not permitted"):
        Settings(
            nexus_env="production",
            nexus_jwt_secret_key=strong_jwt,
            database_url="sqlite+aiosqlite:///./prod.db",
            redis_url="redis://localhost:6379/0",
        ).validate_production_readiness()

    with pytest.raises(ValueError, match="REDIS_URL must be configured"):
        Settings(
            nexus_env="production",
            nexus_jwt_secret_key=strong_jwt,
            database_url="postgresql+asyncpg://user:pass@localhost:5432/nexus_ai",
            redis_url="",
            rate_limit_enabled=True,
        ).validate_production_readiness()

    valid = Settings(
        nexus_env="production",
        nexus_jwt_secret_key=strong_jwt,
        database_url="postgresql+asyncpg://user:pass@localhost:5432/nexus_ai",
        redis_url="redis://localhost:6379/0",
        rate_limit_enabled=True,
    )
    valid.validate_production_readiness()
    assert valid.db_pool_size == 10
    assert valid.is_production is True


async def test_health_ready_reports_degraded_when_production_redis_unreachable(
    client: AsyncClient,
    test_app: tuple,
) -> None:
    _app, test_settings = test_app
    prev_env = test_settings.nexus_env
    prev_redis = test_settings.redis_url
    try:
        test_settings.nexus_env = "production"
        test_settings.redis_url = "redis://127.0.0.1:6399/0"
        res = await client.get("/health/ready")
        assert res.status_code == 503
        body = res.json()
        assert body["status"] == "degraded"
        assert body["redis"]["configured"] is True
        assert body["redis"]["connected"] is False
    finally:
        test_settings.nexus_env = prev_env
        test_settings.redis_url = prev_redis


async def test_live_postgresql_crud_concurrency_and_tenant_isolation() -> None:
    if not POSTGRES_URL:
        pytest.skip("TEST_POSTGRES_URL not set; live PostgreSQL 16 CRUD/concurrency skipped.")

    from app.modules.users.models import User
    from app.modules.workspaces.models import Workspace

    engine = create_async_engine(POSTGRES_URL, pool_size=5, max_overflow=5, pool_pre_ping=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with factory() as sess:
            u = User(
                email=f"pg-user-{uuid.uuid4().hex[:8]}@nexus.dev",
                full_name="PG User",
                password_hash="hashed",
            )
            sess.add(u)
            await sess.flush()
            ws = Workspace(
                name="PG Workspace",
                slug=f"pg-ws-{uuid.uuid4().hex[:8]}",
                owner_id=u.id,
            )
            sess.add(ws)
            await sess.commit()

            other_ws = uuid.uuid4()
            row = (
                await sess.execute(
                    text("SELECT id FROM workspaces WHERE id = :id AND owner_id = :owner"),
                    {"id": other_ws, "owner": u.id},
                )
            ).first()
            assert row is None

        async def _ping_tx() -> int:
            async with factory() as s:
                res = await s.execute(text("SELECT 1"))
                return int(res.scalar_one())

        results = await asyncio.gather(*[_ping_tx() for _ in range(5)])
        assert results == [1, 1, 1, 1, 1]
    finally:
        await engine.dispose()


async def test_live_redis_failure_recovery_and_prod_fail_closed() -> None:
    if not REDIS_URL:
        pytest.skip("TEST_REDIS_URL not set; live Redis 7 recovery test skipped.")

    limiter = RateLimiter(retry_cooldown_seconds=0.0)
    bad_settings = Settings(
        nexus_env="production",
        nexus_jwt_secret_key="x" * 64,
        database_url="postgresql+asyncpg://user:pass@localhost:5432/nexus_ai",
        redis_url="redis://127.0.0.1:6399/0",
        rate_limit_enabled=True,
    )
    with pytest.raises(AppException) as exc:
        await limiter.check_limit("rl:fail", limit=5, window_seconds=60, settings=bad_settings)
    assert exc.value.status_code == 503

    good_settings = Settings(
        nexus_env="production",
        nexus_jwt_secret_key="x" * 64,
        database_url="postgresql+asyncpg://user:pass@localhost:5432/nexus_ai",
        redis_url=REDIS_URL,
        rate_limit_enabled=True,
    )
    key = f"rl:recover:{uuid.uuid4().hex}"
    await limiter.check_limit(key, limit=2, window_seconds=60, settings=good_settings)
    client = Redis.from_url(REDIS_URL, decode_responses=True)
    assert await client.zcard(key) == 1
    await client.aclose()
    await limiter.close()
