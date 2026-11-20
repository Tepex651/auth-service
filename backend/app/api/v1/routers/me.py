from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.service import SettingsDep, get_auth_service
from app.api.v1.schemas.requests.user import ChangeUserPasswordRequest
from app.api.v1.schemas.responses.token import AuthenticationSuccessResponse
from app.api.v1.schemas.responses.user import UserResponse
from app.containers.enums import Environment
from app.db.models.user import User
from app.service.auth_service import AuthService

router = APIRouter(prefix="/v1/users/me", tags=["user"])


@router.get("", response_model=UserResponse)
async def get_me(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    return user


@router.post("/password", response_model=AuthenticationSuccessResponse)
async def change_password(
    body: ChangeUserPasswordRequest,
    response: Response,
    settings: SettingsDep,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    user: Annotated[User, Depends(get_current_user)],
) -> AuthenticationSuccessResponse:
    tokens = await auth_service.change_password(
        user_id=user.id,
        old_password=body.old_password,
        new_password=body.new_password,
    )

    for name, token in (("access_token", tokens.access_token), ("refresh_token", tokens.refresh_token)):
        response.set_cookie(
            key=name,
            value=token.value,
            httponly=True,
            secure=settings.app.env == Environment.PROD,
            samesite="lax",
            path="/",
            max_age=token.expires_in,
        )

    return AuthenticationSuccessResponse(message="Password changed successfully")
