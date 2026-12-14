import asyncio
import time
import uuid
from datetime import datetime, timezone

from fastapi import Depends, Header, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException
from app.core.security import hash_token
from app.db.session import get_db_session
from app.modules.connectors.models import Connector
from app.modules.connectors.repository import ConnectorWireRepository

_connector_bearer = HTTPBearer(auto_error=False)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class ReplayGuard:
    """In-memory sliding-window nonce cache to block replayed wire requests."""

    def __init__(self, ttl_seconds: int = 300) -> None:
        self._ttl = ttl_seconds
        self._seen: dict[str, float] = {}
        self._lock = asyncio.Lock()

    async def check_and_record(self, scope: str, nonce: str) -> None:
        now = time.time()
        key = f"{scope}:{nonce}"
        async with self._lock:
            expired = [k for k, exp in self._seen.items() if exp <= now]
            for k in expired:
                del self._seen[k]
            if key in self._seen:
                raise AppException(
                    code="REPLAY_DETECTED",
                    message="Duplicate request nonce detected.",
                    status_code=status.HTTP_409_CONFLICT,
                )
            self._seen[key] = now + self._ttl

    def reset(self) -> None:
        self._seen.clear()


replay_guard = ReplayGuard()


async def authenticate_connector_token(
    raw_token: str,
    session: AsyncSession,
    *,
    x_connector_id: str | None = None,
) -> Connector:
    """Validate a connector access token and return the active, non-revoked Connector."""
    repo = ConnectorWireRepository(session)
    token_rec = await repo.get_token_by_hash(hash_token(raw_token))
    if token_rec is None or token_rec.token_type != "access":
        raise AppException(
            code="INVALID_CONNECTOR_TOKEN",
            message="Connector access credential is invalid.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    if token_rec.revoked_at is not None:
        raise AppException(
            code="CONNECTOR_TOKEN_REVOKED",
            message="Connector access credential has been revoked.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    if token_rec.expires_at is not None and _ensure_utc(token_rec.expires_at) <= datetime.now(
        timezone.utc
    ):
        raise AppException(
            code="CONNECTOR_TOKEN_EXPIRED",
            message="Connector access credential has expired.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    connector = await repo.get_connector_by_id(token_rec.connector_id)
    if connector is None or not connector.is_active or connector.status == "revoked":
        raise AppException(
            code="CONNECTOR_REVOKED",
            message="Connector is deactivated or revoked.",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    if x_connector_id is not None:
        try:
            claimed_id = uuid.UUID(x_connector_id)
        except ValueError as exc:
            raise AppException(
                code="INVALID_CONNECTOR_ID",
                message="Invalid X-Connector-Id header.",
                status_code=status.HTTP_400_BAD_REQUEST,
            ) from exc
        if claimed_id != connector.id:
            raise AppException(
                code="CONNECTOR_IDENTITY_MISMATCH",
                message="Connector credential does not match X-Connector-Id.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

    return connector


async def get_current_connector(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_connector_bearer),
    x_connector_id: str | None = Header(default=None),
    x_nonce: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> Connector:
    """FastAPI dependency authenticating outbound connector HTTP requests."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppException(
            code="CONNECTOR_AUTH_REQUIRED",
            message="Valid Bearer connector access token is required.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    connector = await authenticate_connector_token(
        credentials.credentials,
        session,
        x_connector_id=x_connector_id,
    )

    if x_nonce:
        await replay_guard.check_and_record(str(connector.id), x_nonce)

    request.state.connector_id = str(connector.id)
    return connector
