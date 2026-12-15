from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import APIRouter, Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException

from app.api.browser_security import BrowserSecurity
from app.api.exceptions import (
    ErrorResponse,
    domain_exception_handler,
    http_exception_handler,
    password_reset_delivery_exception_handler,
    rate_limit_exception_handler,
    request_validation_exception_handler,
)
from app.api.health import router as health_router
from app.api.session_cookies import SessionCookies
from app.api.v1.routers.auth import create_auth_router
from app.api.v1.routers.identity_provider import router as identity_provider_router
from app.api.v1.routers.me import create_me_router
from app.api.v1.routers.permission import router as permission_router
from app.api.v1.routers.user import router as user_router
from app.bootstrap import bootstrap_app
from app.clients.redis_client import create_redis_client
from app.containers.enums import Environment, LogLevel
from app.db.session import init_db
from app.exceptions.auth import PasswordResetDeliveryFailed
from app.exceptions.base import DomainException
from app.exceptions.rate_limit import RateLimitExceeded
from app.metrics import register_metrics, wrap_http_metrics
from app.middlewares.cors import APICORSMiddleware
from app.middlewares.error_handling import ErrorHandlingMiddleware
from app.middlewares.logging import RequestLoggingMiddleware
from app.middlewares.request_validation import RequestValidationMiddleware
from app.middlewares.security_headers import SecurityHeadersMiddleware
from app.security.hasher import AsyncSecureHasher
from app.service.auth_rate_limiter import AuthRateLimiter
from app.settings import Settings, get_settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    concurrency = settings.app.bcrypt_concurrency
    db = settings.db
    if db.connection_pool_size > 0 and db.connection_max_overflow >= 0:
        pool_capacity = db.connection_pool_size + db.connection_max_overflow
        # Keep a connection available for other routes if the pool has room.
        concurrency = min(concurrency, max(1, pool_capacity - 1))

    async with (
        AsyncSecureHasher.create(settings.app.bcrypt_cost, concurrency) as hasher,
        create_redis_client(settings.redis) as redis,
    ):
        app.state.hasher = hasher
        app.state.auth_rate_limiter = AuthRateLimiter(redis, settings.auth_rate_limit, settings.token.secret_key)
        app.state.ready = True
        try:
            yield
        finally:
            app.state.ready = False


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(lifespan=lifespan)
    app.state.ready = False

    _setup_core(app, settings)
    app.include_router(health_router)
    app.state.http_metrics = register_metrics(app, settings.app.metrics_token)
    secure = settings.app.env == Environment.PROD
    browser_security = BrowserSecurity(frozenset(settings.app.allowed_browser_origins), secure=secure)
    _setup_routers(app, SessionCookies(secure=secure), browser_security)
    _setup_exception_handlers(app)
    _setup_middlewares(app, settings)

    return app


def _setup_core(app: FastAPI, settings: Settings) -> None:
    bootstrap_app(settings)
    init_db(settings.db)
    app.state.settings = settings


def _setup_routers(app: FastAPI, session_cookies: SessionCookies, browser_security: BrowserSecurity) -> None:
    api_router = APIRouter(
        prefix="/api",
        dependencies=[Depends(browser_security.protect)],
        responses={"default": {"model": ErrorResponse, "description": "API error"}},
    )
    api_router.get("/v1/auth/csrf", tags=["authentication"])(browser_security.issue_token)

    api_router.include_router(create_auth_router(session_cookies))
    api_router.include_router(create_me_router(session_cookies))
    api_router.include_router(user_router)
    api_router.include_router(identity_provider_router)
    api_router.include_router(permission_router)

    app.include_router(api_router)


def _setup_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainException, domain_exception_handler)
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(PasswordResetDeliveryFailed, password_reset_delivery_exception_handler)
    app.add_exception_handler(RateLimitExceeded, rate_limit_exception_handler)
    app.add_exception_handler(RequestValidationError, request_validation_exception_handler)


def _setup_middlewares(app: FastAPI, settings: Settings) -> None:
    app.add_middleware(SecurityHeadersMiddleware, include_csp=True)
    app.add_middleware(ErrorHandlingMiddleware)
    app.add_middleware(RequestLoggingMiddleware, log_request_body=settings.app.log_level == LogLevel.DEBUG)
    app.add_middleware(RequestValidationMiddleware, max_body_size=1024 * 1024)
    app.add_middleware(
        APICORSMiddleware,
        allow_origins=settings.app.allowed_browser_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


settings = get_settings()
app = create_app(settings)
asgi_app = wrap_http_metrics(app)

if __name__ == "__main__":
    uvicorn.run(
        "app.main:asgi_app",
        host=settings.app.app_host,
        port=int(settings.app.app_port),
        reload=True,
    )
