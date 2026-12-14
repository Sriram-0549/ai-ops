# 16 - PostgreSQL 16 & Redis 7 Integration Validation

**Date:** 2026-12-13  
**Environment Status:** Docker, PostgreSQL 16 (`127.0.0.1:5432`), and Redis 7 (`127.0.0.1:6379`) were **not installed/running** on this Windows host during local validation.

---

## 1. Infrastructure & Configuration Inspected

- `infra/compose/docker-compose.dev.yml`: Defines `postgres:16-alpine` (`5432`, `nexus_ai` / `nexus_user`) and `redis:7-alpine` (`6379`) with healthchecks.
- `.env.example` & `backend/app/core/config.py`: `DATABASE_URL`, `REDIS_URL`, `RATE_LIMIT_ENABLED`, `NEXUS_MASTER_ENCRYPTION_KEY`.
- `backend/app/core/rate_limit.py`: Inspected `RateLimiter` sliding-window implementation.

---

## 2. RateLimiter Resilience Fixes Implemented

1. **Redis Recovery (`_get_redis`)**: Previously, `_redis_checked = True` permanently disabled Redis retries after a single startup ping failure. Replaced with a `retry_cooldown_seconds` (`15.0s`) window so `RateLimiter` automatically reconnects once Redis recovers.
2. **Mid-Request Redis Pipeline Failure (`check_limit`)**: Wrapped `pipe.execute()` in `try/except`:
   - In **development/test**: falls back safely to the in-memory sliding-window limiter (`_check_memory`) without bypassing limits.
   - In **production (`settings.is_production`)**: fails closed with `503 RATE_LIMITER_UNAVAILABLE`.
3. **Concurrency-Safe ZSET Member IDs**: Replaced `f"{now}:{id(pipe)}"` with `f"{now}:{uuid.uuid4().hex}"` to prevent same-millisecond member collisions.

---

## 3. Verification Results (Honest Scope)

- **Backend pytest** (`cd backend; .\.venv\Scripts\pytest.exe -q`): **36 passed, 2 skipped**, `0` failed (`105.99s`).
  - **2 new unit tests passed** (`backend/tests/unit/test_rate_limiter_resilience.py` using `_FakeRedis`): dev fallback + automatic recovery, and production `503` fail-closed behavior.
  - **2 live integration tests skipped** (`backend/tests/integration/test_phase16_postgres_redis.py`):
    - `test_live_postgresql_migrations_and_immutability_triggers` (skipped: `TEST_POSTGRES_URL` not set / PostgreSQL 16 not running).
    - `test_live_redis_rate_limiting` (skipped: `TEST_REDIS_URL` not set / Redis 7 not running).
- **Connector pytest**: **11 passed**, `0` failed, `0` skipped (`1.35s`).
- **Frontend Vitest**: **11 test files, 15 tests passed**, `0` failed (`52.37s`).
- **Frontend Production Build**: `tsc -b && vite build` passed (`0` errors).
- **Ruff Lint** (`rate_limit.py`, `test_rate_limiter_resilience.py`, `test_phase16_postgres_redis.py`): **All checks passed!**

---

## 4. Exact Commands to Run Live PostgreSQL 16 & Redis 7 Tests

Once Docker Desktop (or native PostgreSQL 16 + Redis 7) is installed and running:

```powershell
# 1. Start PostgreSQL 16 and Redis 7
docker compose -f infra/compose/docker-compose.dev.yml up -d

# 2. Run live PostgreSQL + Redis integration tests
cd backend
$env:TEST_POSTGRES_URL = "postgresql+asyncpg://nexus_user:nexus_local_dev_password@127.0.0.1:5432/nexus_ai"
$env:TEST_REDIS_URL = "redis://127.0.0.1:6379/0"
.\.venv\Scripts\pytest.exe tests/integration/test_phase16_postgres_redis.py -v
```
