import pytest

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.rate_limit import RateLimiter


class _FakePipeline:
    def __init__(self, store: dict[str, list[float]], should_fail: bool = False) -> None:
        self._store = store
        self._should_fail = should_fail
        self._ops: list[tuple] = []

    def zremrangebyscore(self, key: str, _min: float, max_score: float) -> None:
        self._ops.append(("trim", key, max_score))

    def zadd(self, key: str, mapping: dict[str, float]) -> None:
        self._ops.append(("add", key, list(mapping.values())[0]))

    def zcard(self, key: str) -> None:
        self._ops.append(("card", key))

    def expire(self, _key: str, _ttl: int) -> None:
        pass

    async def execute(self) -> list[int]:
        if self._should_fail:
            raise ConnectionError("Redis connection lost")
        results = []
        for op in self._ops:
            if op[0] == "trim":
                self._store[op[1]] = [t for t in self._store.get(op[1], []) if t > op[2]]
                results.append(0)
            elif op[0] == "add":
                self._store.setdefault(op[1], []).append(op[2])
                results.append(1)
            elif op[0] == "card":
                results.append(len(self._store.get(op[1], [])))
        return results


class _FakeRedis:
    def __init__(self, healthy: bool = True) -> None:
        self.healthy = healthy
        self.store: dict[str, list[float]] = {}

    async def ping(self) -> bool:
        if not self.healthy:
            raise ConnectionError("Redis unreachable")
        return True

    def pipeline(self) -> _FakePipeline:
        return _FakePipeline(self.store, should_fail=not self.healthy)


async def test_rate_limiter_dev_fallback_and_recovery(monkeypatch) -> None:
    fake_redis = _FakeRedis(healthy=False)
    monkeypatch.setattr(
        "app.core.rate_limit.Redis.from_url",
        lambda *_args, **_kwargs: fake_redis,
    )

    limiter = RateLimiter(retry_cooldown_seconds=0.0)
    dev_settings = Settings(
        nexus_env="development",
        redis_url="redis://127.0.0.1:6379/0",
        rate_limit_enabled=True,
    )

    # Redis down in dev -> falls back to memory and still enforces limit=2
    await limiter.check_limit("k1", limit=2, window_seconds=60, settings=dev_settings)
    await limiter.check_limit("k1", limit=2, window_seconds=60, settings=dev_settings)
    with pytest.raises(AppException) as exc:
        await limiter.check_limit("k1", limit=2, window_seconds=60, settings=dev_settings)
    assert exc.value.status_code == 429

    # Redis recovers -> limiter reconnects and enforces via Redis
    fake_redis.healthy = True
    await limiter.check_limit("k2", limit=1, window_seconds=60, settings=dev_settings)
    with pytest.raises(AppException) as exc2:
        await limiter.check_limit("k2", limit=1, window_seconds=60, settings=dev_settings)
    assert exc2.value.status_code == 429


async def test_rate_limiter_fails_closed_in_production_when_redis_down(monkeypatch) -> None:
    fake_redis = _FakeRedis(healthy=False)
    monkeypatch.setattr(
        "app.core.rate_limit.Redis.from_url",
        lambda *_args, **_kwargs: fake_redis,
    )

    limiter = RateLimiter(retry_cooldown_seconds=0.0)
    prod_settings = Settings(
        nexus_env="production",
        nexus_jwt_secret_key="prod-secret-key-at-least-32-bytes-long-random",
        redis_url="redis://127.0.0.1:6379/0",
        rate_limit_enabled=True,
    )

    with pytest.raises(AppException) as exc:
        await limiter.check_limit("k-prod", limit=5, window_seconds=60, settings=prod_settings)
    assert exc.value.status_code == 503
