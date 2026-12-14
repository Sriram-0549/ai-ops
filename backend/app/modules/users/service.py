from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException
from app.core.security import hash_password, verify_password
from app.modules.users.models import User
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import UserUpdateRequest


class UserService:
    """Business logic for user profile management."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = UserRepository(session)

    async def update_profile(self, user: User, payload: UserUpdateRequest) -> User:
        if payload.full_name is not None:
            user.full_name = payload.full_name.strip()

        if payload.new_password is not None:
            if not payload.current_password or not verify_password(
                payload.current_password, user.password_hash
            ):
                raise AppException(
                    code="INVALID_CREDENTIALS",
                    message="Current password is required and must be valid to set a new password.",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
            user.password_hash = hash_password(payload.new_password)

        await self.session.commit()
        await self.session.refresh(user)
        return user
