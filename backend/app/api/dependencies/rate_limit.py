from typing import Annotated

from fastapi import Body, Depends, Request

from app.api.v1.schemas.requests.user import LDAPLoginRequest, LoginRequest
from app.service.auth_rate_limiter import AuthRateLimiter


def get_auth_rate_limiter(request: Request) -> AuthRateLimiter:
    return request.app.state.auth_rate_limiter


AuthRateLimiterDep = Annotated[AuthRateLimiter, Depends(get_auth_rate_limiter)]


async def limit_login(
    request: Request, credentials: Annotated[LoginRequest, Body()], limiter: AuthRateLimiterDep
) -> LoginRequest:
    identifier = (
        f"{credentials.provider_id}:{credentials.login}"
        if isinstance(credentials, LDAPLoginRequest)
        else credentials.email
    )
    await limiter.check_login(request.client.host if request.client else "unknown", identifier)
    return credentials
