import pytest
from httpx import ASGITransport, AsyncClient
from prometheus_client import Gauge

from app import metrics
from app.settings import AppSettings
from tests.settings import load_test_settings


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
