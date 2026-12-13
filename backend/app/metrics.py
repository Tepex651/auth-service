from secrets import compare_digest

from fastapi import FastAPI, Request, Response, status
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, ProcessCollector, generate_latest
from pydantic import SecretStr


def register_metrics(app: FastAPI, token: SecretStr | None) -> None:
    secret = token.get_secret_value().strip().encode() if token is not None else b""
    if not secret:
        return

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
