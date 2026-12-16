from typing import Annotated

from fastapi import Body, Depends, Request

from app.api.v1.schemas.requests.user import LoginRequest
from app.service.auth_rate_limiter import AuthRateLimiter


def get_auth_rate_limiter(request: Request) -> AuthRateLimiter:
    return request.app.state.auth_rate_limiter


AuthRateLimiterDep = Annotated[AuthRateLimiter, Depends(get_auth_rate_limiter)]


async def limit_login(
    request: Request, credentials: Annotated[LoginRequest, Body()], limiter: AuthRateLimiterDep
) -> LoginRequest:
    ip = request.client.host if request.client else "unknown"
    await limiter.check_login(ip, credentials.login, provider_id=credentials.provider_id)
    return credentials
