from typing import Annotated

from fastapi import Depends, Request

from app.api.v1.schemas.requests.user import LoginUserRequest
from app.service.auth_rate_limiter import AuthRateLimiter


def get_auth_rate_limiter(request: Request) -> AuthRateLimiter:
    return request.app.state.auth_rate_limiter


AuthRateLimiterDep = Annotated[AuthRateLimiter, Depends(get_auth_rate_limiter)]


async def limit_login(request: Request, credentials: LoginUserRequest, limiter: AuthRateLimiterDep) -> LoginUserRequest:
    await limiter.check_login(request.client.host if request.client else "unknown", credentials.email)
    return credentials
