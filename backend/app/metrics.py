import logging
from secrets import compare_digest
from time import perf_counter

from fastapi import FastAPI, Request, Response, status
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    ProcessCollector,
    generate_latest,
)
from pydantic import SecretStr
from starlette._utils import get_route_path
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)
HTTP_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "CONNECT", "TRACE"})


class HTTPMetrics:
    def __init__(self, registry: CollectorRegistry) -> None:
        self.responses = Counter(
            "auth_service_http_requests_total",
            "HTTP responses started by the API.",
            ("method", "route", "status_code"),
            registry=registry,
        )
        self.duration = Histogram(
            "auth_service_http_request_duration_seconds",
            "Time from API entry to the first response headers in seconds.",
            ("method", "route"),
            buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 15, 30),
            registry=registry,
        )

    def wrap(self, app: ASGIApp) -> ASGIApp:
        async def instrumented_app(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] != "http":
                await app(scope, receive, send)
                return

            path = get_route_path(scope)
            if path != "/api" and not path.startswith("/api/"):
                await app(scope, receive, send)
                return

            started_at = perf_counter()
            response_started = False

            async def observe_start(message: Message) -> None:
                nonlocal response_started
                if message["type"] != "http.response.start" or response_started:
                    await send(message)
                    return

                response_started = True
                duration = perf_counter() - started_at
                await send(message)
                self.observe(scope, message["status"], duration)

            await app(scope, receive, observe_start)

        return instrumented_app

    def observe(self, scope: Scope, status_code: int, duration: float) -> None:
        try:
            if not 100 <= status_code <= 599:
                return

            method = scope["method"]
            if method not in HTTP_METHODS:
                method = "OTHER"
            matched_route = scope.get("route")
            route = matched_route.path_format if isinstance(matched_route, Route) else "__unresolved__"
            self.responses.labels(method, route, str(status_code)).inc()
            self.duration.labels(method, route).observe(duration)
        except Exception:
            logger.exception("Failed to record HTTP metrics")


def wrap_http_metrics(app: FastAPI) -> ASGIApp:
    metrics: HTTPMetrics | None = app.state.http_metrics
    return metrics.wrap(app) if metrics is not None else app


def register_metrics(app: FastAPI, token: SecretStr | None) -> HTTPMetrics | None:
    secret = token.get_secret_value().strip().encode() if token is not None else b""
    if not secret:
        return None

    registry = CollectorRegistry()
    ProcessCollector(registry=registry)

    @app.get("/metrics", include_in_schema=False)
    def metrics(request: Request) -> Response:
        headers = {"Cache-Control": "no-store"}
        authorization = request.headers.getlist("authorization")
        if len(authorization) == 1:
            scheme, _, credentials = authorization[0].partition(" ")
            if scheme.lower() == "bearer" and compare_digest(credentials.lstrip(" ").encode("latin-1"), secret):
                return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST, headers=headers)

        return Response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={**headers, "WWW-Authenticate": "Bearer"},
        )

    return HTTPMetrics(registry)
