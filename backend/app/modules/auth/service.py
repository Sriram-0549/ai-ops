import uuid
from datetime import datetime, timedelta, timezone

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.modules.auth.repository import AuthSessionRepository
from app.modules.auth.schemas import LoginRequest, RegisterRequest, TokenPairResponse
from app.modules.users.models import User
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import UserPublic


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class AuthService:
    """Authentication and rotating refresh session service."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.users = UserRepository(session)
        self.sessions = AuthSessionRepository(session)

    async def _issue_tokens(
        self,
        user: User,
        *,
        token_family_id: uuid.UUID | None = None,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> TokenPairResponse:
        access_token, expires_in = create_access_token(user.id, self.settings)
        raw_refresh = generate_refresh_token()
        family_id = token_family_id or uuid.uuid4()
        expires_at = datetime.now(timezone.utc) + timedelta(
            days=self.settings.nexus_refresh_token_expire_days
        )

        await self.sessions.create_session(
            user_id=user.id,
            refresh_token_hash=hash_token(raw_refresh),
            token_family_id=family_id,
            expires_at=expires_at,
            user_agent=user_agent,
            ip_address=ip_address,
        )
        await self.session.commit()
        await self.session.refresh(user)

        return TokenPairResponse(
            access_token=access_token,
            refresh_token=raw_refresh,
            expires_in=expires_in,
            user=UserPublic.model_validate(user),
        )

    async def register(
        self,
        payload: RegisterRequest,
        *,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> TokenPairResponse:
        existing = await self.users.get_by_email(payload.email)
        if existing is not None:
            raise AppException(
                code="EMAIL_ALREADY_REGISTERED",
                message="An account with this email already exists.",
                status_code=status.HTTP_409_CONFLICT,
            )

        user = await self.users.create(
            email=payload.email,
            full_name=payload.full_name,
            password_hash=hash_password(payload.password),
        )
        await self.users.touch_last_login(user)
        return await self._issue_tokens(
            user,
            user_agent=user_agent,
            ip_address=ip_address,
        )

    async def login(
        self,
        payload: LoginRequest,
        *,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> TokenPairResponse:
        user = await self.users.get_by_email(payload.email)
        if user is None or not verify_password(payload.password, user.password_hash):
            raise AppException(
                code="INVALID_CREDENTIALS",
                message="Invalid email or password.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        if not user.is_active:
            raise AppException(
                code="ACCOUNT_DISABLED",
                message="This user account is disabled.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        await self.users.touch_last_login(user)
        return await self._issue_tokens(
            user,
            user_agent=user_agent,
            ip_address=ip_address,
        )

    async def refresh(
        self,
        raw_refresh_token: str,
        *,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> TokenPairResponse:
        token_record = await self.sessions.get_by_token_hash(hash_token(raw_refresh_token))
        if token_record is None:
            raise AppException(
                code="INVALID_REFRESH_TOKEN",
                message="Refresh token is invalid or expired.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        if token_record.revoked_at is not None:
            # Refresh token reuse detected -> revoke entire token family immediately.
            await self.sessions.revoke_token_family(token_record.token_family_id)
            await self.session.commit()
            raise AppException(
                code="REFRESH_TOKEN_REUSED",
                message="Refresh token reuse detected. Session family has been revoked.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        if _ensure_utc(token_record.expires_at) <= datetime.now(timezone.utc):
            await self.sessions.revoke_session(token_record)
            await self.session.commit()
            raise AppException(
                code="REFRESH_TOKEN_EXPIRED",
                message="Refresh token has expired.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        user = await self.users.get_by_id(token_record.user_id)
        if user is None or not user.is_active:
            await self.sessions.revoke_token_family(token_record.token_family_id)
            await self.session.commit()
            raise AppException(
                code="ACCOUNT_DISABLED",
                message="User account is unavailable or disabled.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        await self.sessions.revoke_session(token_record)
        return await self._issue_tokens(
            user,
            token_family_id=token_record.token_family_id,
            user_agent=user_agent,
            ip_address=ip_address,
        )

    async def logout(self, raw_refresh_token: str) -> None:
        token_record = await self.sessions.get_by_token_hash(hash_token(raw_refresh_token))
        if token_record is not None:
            await self.sessions.revoke_session(token_record)
            await self.session.commit()
