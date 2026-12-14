from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limit
from app.db.session import get_db_session
from app.modules.auth.schemas import (
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPairResponse,
)
from app.modules.auth.service import AuthService

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _client_meta(request: Request) -> tuple[str | None, str | None]:
    user_agent = request.headers.get("user-agent")
    ip_address = request.client.host if request.client else None
    return user_agent, ip_address


@router.post(
    "/register",
    response_model=TokenPairResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("auth_register", "rate_limit_auth_per_minute"))],
)
async def register(
    payload: RegisterRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_db_session),
) -> TokenPairResponse:
    """Register a new user account and issue initial access + refresh tokens."""
    user_agent, ip_address = _client_meta(request)
    service = AuthService(session, settings)
    return await service.register(payload, user_agent=user_agent, ip_address=ip_address)


@router.post(
    "/login",
    response_model=TokenPairResponse,
    dependencies=[Depends(rate_limit("auth_login", "rate_limit_auth_per_minute"))],
)
async def login(
    payload: LoginRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_db_session),
) -> TokenPairResponse:
    """Authenticate credentials and issue an access + rotating refresh token pair."""
    user_agent, ip_address = _client_meta(request)
    service = AuthService(session, settings)
    return await service.login(payload, user_agent=user_agent, ip_address=ip_address)


@router.post(
    "/refresh",
    response_model=TokenPairResponse,
    dependencies=[Depends(rate_limit("auth_refresh", "rate_limit_auth_per_minute"))],
)
async def refresh_session(
    payload: RefreshRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_db_session),
) -> TokenPairResponse:
    """Rotate refresh token and issue a fresh token pair."""
    user_agent, ip_address = _client_meta(request)
    service = AuthService(session, settings)
    return await service.refresh(
        payload.refresh_token,
        user_agent=user_agent,
        ip_address=ip_address,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    payload: LogoutRequest,
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Revoke the provided refresh token session."""
    service = AuthService(session, settings)
    await service.logout(payload.refresh_token)
