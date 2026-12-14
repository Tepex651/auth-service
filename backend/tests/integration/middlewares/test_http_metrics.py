from asyncio import CancelledError

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from prometheus_client import CollectorRegistry
from starlette.responses import JSONResponse
from starlette.types import Message, Scope

from app.metrics import HTTPMetrics

RESPONSES = "auth_service_http_requests_total"
DURATION = "auth_service_http_request_duration_seconds"


async def test_http_metrics_count_framework_responses_by_route_template():
    api = FastAPI()
    registry = CollectorRegistry()

    @api.get("/api/users/{user_id}")
    async def get_user(user_id: int):
        return {"id": user_id}

    @api.get("/api/fail")
    async def fail():
        raise RuntimeError("unhandled error")

    app = HTTPMetrics(registry).wrap(api)
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        assert (await client.get("/api/users/17")).status_code == 200
        assert (await client.get("/api/users/31")).status_code == 200
        assert (await client.get("/api/users/invalid")).status_code == 422
        assert (await client.post("/api/users/31")).status_code == 405
        assert (await client.get("/api/fail")).status_code == 500
        assert (await client.request("CUSTOM", "/api/missing/17")).status_code == 404
        assert (await client.request("ANOTHER", "/api/missing/31")).status_code == 404
        for path in ("/health/live", "/metrics", "/api-docs"):
            assert (await client.get(path)).status_code == 404

    assert (
        registry.get_sample_value(RESPONSES, {"method": "GET", "route": "/api/users/{user_id}", "status_code": "200"})
        == 2
    )
    assert (
        registry.get_sample_value(RESPONSES, {"method": "GET", "route": "/api/users/{user_id}", "status_code": "422"})
        == 1
    )
    assert (
        registry.get_sample_value(RESPONSES, {"method": "POST", "route": "/api/users/{user_id}", "status_code": "405"})
        == 1
    )
    assert registry.get_sample_value(RESPONSES, {"method": "GET", "route": "/api/fail", "status_code": "500"}) == 1
    assert (
        registry.get_sample_value(RESPONSES, {"method": "OTHER", "route": "__unresolved__", "status_code": "404"}) == 2
    )
    assert (
        registry.get_sample_value(RESPONSES, {"method": "GET", "route": "__unresolved__", "status_code": "404"}) is None
    )
    assert registry.get_sample_value(f"{DURATION}_count", {"method": "GET", "route": "/api/users/{user_id}"}) == 3


@pytest.mark.parametrize("outcome", ["success", "failed_send", "cancelled"])
async def test_observation_uses_first_headers_only_after_successful_send(mocker, outcome):
    registry = CollectorRegistry()
    clock = mocker.patch("app.metrics.perf_counter", side_effect=[10.0, 10.025])
    header: Message = {"type": "http.response.start", "status": 200, "headers": []}
    labels = {"method": "GET", "route": "__unresolved__"}
    response_labels = {**labels, "status_code": "200"}

    async def api(scope, receive, send):
        if outcome == "cancelled":
            raise CancelledError
        await send(header)
        await send({"type": "http.response.body", "body": b"ok"})

    async def send(message):
        if message is header:
            assert registry.get_sample_value(RESPONSES, response_labels) is None
            if outcome == "failed_send":
                raise OSError("client connection closed")

    scope: Scope = {"type": "http", "method": "GET", "path": "/prefix/api", "root_path": "/prefix"}
    app = HTTPMetrics(registry).wrap(api)
    receive = mocker.AsyncMock()

    if outcome == "cancelled":
        with pytest.raises(CancelledError):
            await app(scope, receive, send)
        assert clock.call_count == 1
    elif outcome == "failed_send":
        with pytest.raises(OSError, match="client connection closed"):
            await app(scope, receive, send)
    else:
        await app(scope, receive, send)
        assert registry.get_sample_value(RESPONSES, response_labels) == 1
        assert registry.get_sample_value(f"{DURATION}_count", labels) == 1
        assert registry.get_sample_value(f"{DURATION}_sum", labels) == pytest.approx(0.025)
        assert clock.call_count == 2
        return

    assert registry.get_sample_value(RESPONSES, response_labels) is None
    assert registry.get_sample_value(f"{DURATION}_count", labels) is None


async def test_metrics_failure_preserves_http_response(mocker):
    api = FastAPI()

    @api.get("/api/test")
    async def response():
        result = JSONResponse({"detail": "ok"}, status_code=202, headers={"X-API-Test": "present"})
        result.set_cookie("example", "cookie-value")
        return result

    metrics = HTTPMetrics(CollectorRegistry())
    mocker.patch.object(metrics.duration, "labels", side_effect=RuntimeError("observation failed"))
    async with (
        AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as baseline,
        AsyncClient(transport=ASGITransport(app=metrics.wrap(api)), base_url="http://test") as instrumented,
    ):
        expected = await baseline.get("/api/test")
        actual = await instrumented.get("/api/test")

    assert actual.status_code == expected.status_code
    assert actual.headers == expected.headers
    assert actual.content == expected.content
