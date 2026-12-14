import asyncio
import logging
import time
import uuid
from collections import defaultdict, deque

from fastapi import Depends, Request, status
from redis.asyncio import Redis

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException

logger = logging.getLogger(__name__)


class RateLimiter:
    """Sliding-window rate limiter backed by Redis with dev-only in-memory fallback."""

    def __init__(self, retry_cooldown_seconds: float = 15.0) -> None:
        self._memory_windows: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()
        self._redis: Redis | None = None
        self._redis_available = False
        self._last_check_monotonic = 0.0
        self._retry_cooldown_seconds = retry_cooldown_seconds

    async def _get_redis(self, settings: Settings) -> Redis | None:
        if not settings.redis_url:
            return None
        if self._redis is not None and self._redis_available:
            return self._redis

        now_mono = time.monotonic()
        if (
            self._last_check_monotonic > 0.0
            and (now_mono - self._last_check_monotonic) < self._retry_cooldown_seconds
        ):
            return None

        self._last_check_monotonic = now_mono
        try:
            client = Redis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=2.0,
                socket_timeout=2.0,
                health_check_interval=30,
            )
            await client.ping()
            self._redis = client
            self._redis_available = True
            return self._redis
        except Exception as exc:  # pragma: no cover - depends on external Redis
            if settings.is_production:
                raise AppException(
                    code="RATE_LIMITER_UNAVAILABLE",
                    message="Rate limiting backend is temporarily unavailable.",
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                ) from exc
            logger.warning("Redis unavailable (%s); using in-memory dev rate limiter", exc)
            self._redis = None
            self._redis_available = False
            return None

    async def ping_health(self, settings: Settings) -> tuple[bool, str | None]:
        """Verify live Redis connectivity for /health/ready."""
        if not settings.redis_url:
            return False, None
        try:
            client = self._redis or Redis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=2.0,
                socket_timeout=2.0,
            )
            await client.ping()
            self._redis = client
            self._redis_available = True
            return True, None
        except Exception as exc:
            self._redis = None
            self._redis_available = False
            return False, str(exc)

    async def close(self) -> None:
        if self._redis is not None:
            try:
                await self._redis.aclose()
            except Exception:
                pass
            self._redis = None
            self._redis_available = False

    async def _check_memory(self, key: str, limit: int, window_seconds: int, now: float) -> None:
        window_start = now - window_seconds
        async with self._lock:
            bucket = self._memory_windows[key]
            while bucket and bucket[0] <= window_start:
                bucket.popleft()
            if len(bucket) >= limit:
                raise AppException(
                    code="RATE_LIMIT_EXCEEDED",
                    message="Too many requests. Please slow down and try again shortly.",
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                )
            bucket.append(now)

    async def check_limit(
        self,
        key: str,
        limit: int,
        window_seconds: int,
        settings: Settings,
    ) -> None:
        if not settings.rate_limit_enabled:
            return

        redis_client = await self._get_redis(settings)
        now = time.time()
        window_start = now - window_seconds

        if redis_client is not None:
            try:
                pipe = redis_client.pipeline()
                member = f"{now}:{uuid.uuid4().hex}"
                pipe.zremrangebyscore(key, 0, window_start)
                pipe.zadd(key, {member: now})
                pipe.zcard(key)
                pipe.expire(key, window_seconds)
                results = await pipe.execute()
                count = int(results[2])
            except Exception as exc:
                self._redis = None
                self._redis_available = False
                self._last_check_monotonic = time.monotonic()
                if settings.is_production:
                    raise AppException(
                        code="RATE_LIMITER_UNAVAILABLE",
                        message="Rate limiting backend is temporarily unavailable.",
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    ) from exc
                logger.warning("Redis pipeline failed (%s); falling back to memory limiter", exc)
                await self._check_memory(key, limit, window_seconds, now)
                return

            if count > limit:
                raise AppException(
                    code="RATE_LIMIT_EXCEEDED",
                    message="Too many requests. Please slow down and try again shortly.",
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                )
            return

        await self._check_memory(key, limit, window_seconds, now)

    def reset_memory(self) -> None:
        self._memory_windows.clear()
        self._redis = None
        self._redis_available = False
        self._last_check_monotonic = 0.0


rate_limiter = RateLimiter()


def rate_limit(scope: str, limit_attr: str = "rate_limit_default_per_minute"):
    """FastAPI dependency enforcing a per-IP sliding-window limit."""

    async def _dependency(
        request: Request,
        settings: Settings = Depends(get_settings),
    ) -> None:
        client_ip = request.client.host if request.client else "unknown"
        limit = getattr(settings, limit_attr)
        key = f"rl:{scope}:{client_ip}"
        await rate_limiter.check_limit(key=key, limit=limit, window_seconds=60, settings=settings)

    return _dependency
