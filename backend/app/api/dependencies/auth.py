from typing import Annotated
from uuid import UUID

from fastapi import Cookie, Depends, HTTPException, Request, status

from app.api.dependencies.service import get_token_service, get_user_service
from app.containers.auth import AuthContext
from app.db.models.user import User
from app.exceptions.auth import InvalidSession
from app.exceptions.token import TokenExpired, TokenValidatorMismatch
from app.exceptions.user import UserNotFound
from app.service.token_service import TokenService
from app.service.user_service import UserService


def require_access_token(
    request: Request,
    token_service: Annotated[TokenService, Depends(get_token_service)],
    token: str | None = Cookie(default=None, alias="access_token"),
) -> AuthContext:
    if not token:
        raise InvalidSession()

    try:
        decoded = token_service.verify_access_token(token=token)
        auth_context = AuthContext(
            user_id=UUID(decoded["sub"]),
            is_admin=decoded.get("is_admin", False),
        )

        request.state.auth_context = auth_context

        return auth_context

    except (TokenExpired, TokenValidatorMismatch, KeyError, TypeError, ValueError) as err:
        raise InvalidSession() from err


async def get_current_user(
    auth_context: Annotated[AuthContext, Depends(require_access_token)],
    user_service: Annotated[UserService, Depends(get_user_service)],
) -> User:
    try:
        user = await user_service.get_user(auth_context.user_id)
    except UserNotFound as err:
        raise InvalidSession() from err

    if not user.active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user",
        )

    if not user.email_confirmed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email not verified. Please verify your email first.",
        )

    return user


def admin_only(user: Annotated[User, Depends(get_current_user)]) -> User:
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Permission denied",
        )

    return user
