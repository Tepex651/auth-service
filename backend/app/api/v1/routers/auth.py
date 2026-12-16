from typing import Annotated

import structlog
from fastapi import APIRouter, Cookie, Depends, Response, status
from pydantic import ValidationError

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.rate_limit import limit_login
from app.api.dependencies.service import get_auth_service, get_iam_service, get_identity_service
from app.api.exceptions import build_error_response
from app.api.session_cookies import SessionCookies
from app.api.v1.schemas.base import ListResponse
from app.api.v1.schemas.queries.token import ResetPasswordQuery
from app.api.v1.schemas.requests.mfa import ConfirmMFASetupRequest
from app.api.v1.schemas.requests.user import (
    ConfirmResetUserPasswordRequest,
    CreateUserRequest,
    LoginRequest,
    ResetUserPasswordRequest,
)
from app.api.v1.schemas.responses.identity_provider import LoginProviderResponse
from app.api.v1.schemas.responses.mfa import MFAEnableResponse, MFARequiredResponse
from app.api.v1.schemas.responses.token import AuthenticationSuccessResponse, LoginResponse
from app.api.v1.schemas.responses.user import ConfirmResetPasswordResponse, RegisterResponse, ResetPasswordResponse
from app.containers.auth import AuthTokens
from app.containers.identity import LoginCredentials
from app.db.models.user import User
from app.exceptions.auth import InvalidRefreshToken, InvalidSession, RefreshTokenReuseDetected
from app.exceptions.token import TokenExpired, TokenFormatInvalid, TokenNotFound, TokenRevoked, TokenValidatorMismatch
from app.service.auth_service import AuthService
from app.service.iam_service import IAMService
from app.service.identity_service import IdentityService

logger = structlog.get_logger(__name__)

_INVALID_REFRESH_TOKEN = (
    InvalidRefreshToken,
    TokenExpired,
    TokenFormatInvalid,
    TokenNotFound,
    TokenRevoked,
    TokenValidatorMismatch,
)


def create_auth_router(session_cookies: SessionCookies) -> APIRouter:
    router = APIRouter(prefix="/v1/auth", tags=["authentication"])

    @router.post(
        "/register",
        response_model=RegisterResponse,
        status_code=status.HTTP_202_ACCEPTED,
    )
    async def register(
        body: CreateUserRequest,
        auth_service: Annotated[AuthService, Depends(get_auth_service)],
    ):
        await auth_service.register(username=body.username, password=body.password, email=body.email)

        return RegisterResponse(email=body.email)

    @router.post("/login", response_model=LoginResponse)
    async def login(
        credentials: Annotated[LoginRequest, Depends(limit_login)],
        response: Response,
        iam_service: Annotated[IAMService, Depends(get_iam_service)],
    ) -> LoginResponse:
        result = await iam_service.sign_in(
            credentials.provider_id, LoginCredentials(credentials.login, credentials.password)
        )

        if isinstance(result, AuthTokens):
            session_cookies.set(response, result)
            return AuthenticationSuccessResponse()

        return MFARequiredResponse(challenge_token=result.challenge_token)

    @router.get("/login-providers")
    async def get_login_providers(
        identity_service: Annotated[IdentityService, Depends(get_identity_service)],
    ) -> ListResponse[LoginProviderResponse]:
        providers = await identity_service.get_login_providers()
        data = []
        for provider in providers:
            try:
                data.append(LoginProviderResponse.from_provider(provider))
            except ValidationError:
                logger.warning("login_provider_configuration_invalid", provider_id=provider.id)
        return ListResponse[LoginProviderResponse](data=data, count=len(data))

    @router.post(
        "/refresh",
        response_model=LoginResponse,
    )
    async def refresh(
        response: Response,
        auth_service: Annotated[AuthService, Depends(get_auth_service)],
        refresh_token: str | None = Cookie(default=None),
    ) -> LoginResponse | Response:
        if not refresh_token:
            raise InvalidSession()
        try:
            result = await auth_service.refresh_tokens(refresh_token)
        except RefreshTokenReuseDetected:
            # Let the database dependency commit the revocation before sending the 401.
            error = InvalidSession()
            return build_error_response(
                status_code=error.http_status, error_type=error.error_type, message=error.get_message()
            )
        except _INVALID_REFRESH_TOKEN as exc:
            raise InvalidSession() from exc

        if isinstance(result, AuthTokens):
            session_cookies.set(response, result)
            return AuthenticationSuccessResponse()

        return MFARequiredResponse(challenge_token=result.challenge_token)

    @router.post(
        "/logout",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    async def logout(
        response: Response,
        auth_service: Annotated[AuthService, Depends(get_auth_service)],
        refresh_token: str | None = Cookie(default=None),
    ):
        if refresh_token:
            try:
                await auth_service.logout(refresh_token)
            except _INVALID_REFRESH_TOKEN:
                pass

        session_cookies.clear(response)

    @router.post("/reset-password", response_model=ResetPasswordResponse)
    async def reset_password(
        body: ResetUserPasswordRequest,
        auth_service: Annotated[AuthService, Depends(get_auth_service)],
    ) -> ResetPasswordResponse:
        await auth_service.initiate_password_reset(email=body.email)
        return ResetPasswordResponse()

    @router.post("/reset-password/confirm", response_model=ConfirmResetPasswordResponse)
    async def confirm_reset_password(
        auth_service: Annotated[AuthService, Depends(get_auth_service)],
        body: ConfirmResetUserPasswordRequest,
    ) -> ConfirmResetPasswordResponse:
        await auth_service.reset_password(
            token=body.token,
            new_password=body.new_password,
        )
        return ConfirmResetPasswordResponse()

    @router.get("/confirm-email", status_code=status.HTTP_201_CREATED)
    async def confirm_email(
        query: Annotated[ResetPasswordQuery, Depends()],
        auth_service: Annotated[AuthService, Depends(get_auth_service)],
    ):
        await auth_service.confirm_email(token=query.token)

    @router.post("/mfa/enable", response_model=MFAEnableResponse)
    async def enable_mfa(
        auth_service: Annotated[AuthService, Depends(get_auth_service)],
        user: Annotated[User, Depends(get_current_user)],
    ):
        return await auth_service.enable_mfa(user=user)

    @router.post("/mfa/verify")
    async def verify_mfa(
        body: ConfirmMFASetupRequest,
        response: Response,
        auth_service: Annotated[AuthService, Depends(get_auth_service)],
    ) -> AuthenticationSuccessResponse | None:
        try:
            tokens = await auth_service.verify_mfa_challenge(code=body.code, challenge_token=body.challenge_token)
        except InvalidRefreshToken as exc:
            raise InvalidSession() from exc
        if tokens is not None:
            session_cookies.set(response, tokens)
            return AuthenticationSuccessResponse()
        return None

    @router.post("/mfa/disable", response_model=MFARequiredResponse)
    async def disable_mfa(
        auth_service: Annotated[AuthService, Depends(get_auth_service)],
        user: Annotated[User, Depends(get_current_user)],
    ):
        return await auth_service.disable_mfa(user)

    return router
