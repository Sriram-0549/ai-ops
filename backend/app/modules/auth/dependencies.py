import uuid

import jwt
from fastapi import Depends, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException
from app.core.security import decode_access_token
from app.db.session import get_db_session
from app.modules.users.models import User
from app.modules.users.repository import UserRepository

_bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_active_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_db_session),
) -> User:
    """Validate Bearer JWT access token and return the active User entity."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppException(
            code="AUTHENTICATION_REQUIRED",
            message="Valid Bearer authentication credentials are required.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    try:
        payload = decode_access_token(credentials.credentials, settings)
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise AppException(
            code="INVALID_ACCESS_TOKEN",
            message="Access token is invalid or expired.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        ) from exc

    user = await UserRepository(session).get_by_id(user_id)
    if user is None or not user.is_active:
        raise AppException(
            code="ACCOUNT_UNAVAILABLE",
            message="Authenticated user account does not exist or is inactive.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    return user
