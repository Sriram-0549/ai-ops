from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limiter
from app.db.base import Base
from app.db.session import get_db_session
from app.main import create_app
from app.modules.connectors.dependencies import replay_guard
from app.modules.rbac.catalog import ensure_system_rbac_seeded


@pytest.fixture
async def test_app(tmp_path: Path):
    db_file = tmp_path / "test_nexus.db"
    test_settings = Settings(
        nexus_env="test",
        database_url=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        redis_url="",
        nexus_jwt_secret_key="test-secret-key-at-least-32-bytes-long-for-pytest",
        rate_limit_enabled=True,
        rate_limit_auth_per_minute=20,
    )

    engine = create_async_engine(
        test_settings.database_url,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async with session_factory() as seed_session:
        await ensure_system_rbac_seeded(seed_session)

    app = create_app()

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db_session] = override_get_db
    rate_limiter.reset_memory()
    replay_guard.reset()

    yield app, test_settings

    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.fixture
async def client(test_app):
    app, _settings = test_app
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client
