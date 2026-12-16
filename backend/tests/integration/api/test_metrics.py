import pytest
from httpx import ASGITransport, AsyncClient
from prometheus_client import Gauge
from prometheus_client.parser import text_string_to_metric_families
from pydantic import SecretStr

from app import metrics
from app.settings import AppSettings
from tests.browser_client import BrowserClient
from tests.settings import DEFAULT_TEST_PASSWORD, load_test_settings


@pytest.fixture
def settings_from_env(test_settings):
    def load():
        return test_settings.model_copy(
            update={"app": load_test_settings(AppSettings, **test_settings.app.model_dump(exclude={"metrics_token"}))}
        )

    return load


@pytest.mark.parametrize("token", [None, "", "   "])
async def test_metrics_route_is_disabled_without_token(settings_from_env, monkeypatch, token):
    from app.main import create_app

    if token is None:
        monkeypatch.delenv("METRICS_TOKEN", raising=False)
    else:
        monkeypatch.setenv("METRICS_TOKEN", token)
    app = create_app(settings_from_env())

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/metrics")).status_code == 404


async def test_metrics_require_a_bearer_token_and_use_separate_registries(settings_from_env, monkeypatch, mocker):
    from app.main import create_app

    monkeypatch.setenv("METRICS_TOKEN", "scrape-test-secret")
    settings = settings_from_env()
    # A Gauge makes registry isolation observable on any OS.
    collectors = []

    def register_collector(*, registry):
        collectors.append(Gauge("test_registry_value", "Registry isolation probe", registry=registry))

    mocker.patch("app.metrics.ProcessCollector", side_effect=register_collector)
    apps = [create_app(settings), create_app(settings)]
    collectors[0].set(9)

    render = mocker.spy(metrics, "generate_latest")
    valid_header = {"Authorization": "Bearer scrape-test-secret"}
    async with AsyncClient(transport=ASGITransport(app=apps[0]), base_url="http://test") as client:
        for headers in (
            {},
            {"Cookie": "access_token=scrape-test-secret"},
            {"Authorization": "Bearer invalid"},
            {"Authorization": "Basic scrape-test-secret"},
            {"Authorization": "Bearer"},
            [("Authorization", "Bearer scrape-test-secret"), ("Authorization", "Bearer invalid")],
        ):
            response = await client.get("/metrics", headers=headers)
            assert response.status_code == 401
            assert response.headers["www-authenticate"] == "Bearer"
        render.assert_not_called()

        response = await client.get("/metrics", headers=valid_header)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/plain")
        assert response.headers["cache-control"] == "no-store"
        assert "test_registry_value 9.0" in response.text
        assert "/metrics" not in apps[0].openapi()["paths"]

    async with AsyncClient(transport=ASGITransport(app=apps[1]), base_url="http://test") as client:
        response = await client.get("/metrics", headers=valid_header)
        assert response.status_code == 200
        assert "test_registry_value 0.0" in response.text


@pytest.mark.postgres
@pytest.mark.asyncio(loop_scope="session")
async def test_http_metrics_export_with_real_authentication(api_app, account_factory, test_settings):
    from app.main import create_app

    account = await account_factory()
    app_settings = test_settings.app.model_copy(update={"metrics_token": SecretStr("scrape-test-secret")})
    app = create_app(test_settings.model_copy(update={"app": app_settings}))
    app.dependency_overrides.update(api_app.dependency_overrides)
    valid_header = {"Authorization": "Bearer scrape-test-secret"}
    async with (
        app.router.lifespan_context(app),
        BrowserClient(
            transport=ASGITransport(app=metrics.wrap_http_metrics(app)), base_url="https://auth.localhost"
        ) as client,
    ):
        assert (await client.get("/api/v1/users/me")).status_code == 401
        login = await client.post(
            "/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD}
        )
        assert login.status_code == 200
        assert login.cookies.get("access_token")
        assert (await client.get("/api/v1/users/me")).json()["email"] == account.email
        assert (await client.get(f"/api/v1/users/{account.id}")).status_code == 403
        assert (
            await client.options(
                "/api/v1/auth/login",
                headers={"Origin": "https://auth.localhost", "Access-Control-Request-Method": "POST"},
            )
        ).status_code == 200
        assert (
            await client.post("/api/v1/auth/login", content="test", headers={"Content-Type": "text/plain"})
        ).status_code == 415
        assert (await client.post("/api/v1/auth/login", headers={"Content-Length": "1048577"})).status_code == 413
        assert (await client.get("/health/ready")).status_code == 200
        assert (await client.get("/metrics")).status_code == 401
        response = await client.get("/metrics", headers=valid_header)

    assert response.status_code == 200
    samples = [sample for family in text_string_to_metric_families(response.text) for sample in family.samples]
    counts = {
        (sample.labels["method"], sample.labels["route"], sample.labels["status_code"]): sample.value
        for sample in samples
        if sample.name == "auth_service_http_requests_total"
    }
    assert counts == {
        ("GET", "/api/v1/auth/csrf", "200"): 1,
        ("POST", "/api/v1/auth/login", "200"): 1,
        ("GET", "/api/v1/users/me", "200"): 1,
        ("GET", "/api/v1/users/me", "401"): 1,
        ("GET", "/api/v1/users/{user_id}", "403"): 1,
        ("OPTIONS", "__unresolved__", "200"): 1,
        ("POST", "__unresolved__", "413"): 1,
        ("POST", "__unresolved__", "415"): 1,
    }
    assert (
        sum(sample.value for sample in samples if sample.name == "auth_service_http_request_duration_seconds_count")
        == 8
    )
