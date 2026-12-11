from http.cookies import SimpleCookie

import pytest

from tests.settings import DEFAULT_TEST_PASSWORD

from app.containers.enums import Environment

pytestmark = [pytest.mark.postgres, pytest.mark.asyncio(loop_scope="session")]

ORIGIN = "https://auth.localhost"
OTHER_ORIGIN = "https://untrusted.localhost"
CSRF = "/api/v1/auth/csrf"


@pytest.mark.parametrize("api_app", [Environment.DEV, Environment.PROD], indirect=True)
async def test_csrf_bootstrap_is_reusable_and_not_cacheable(api_client, api_app):
    secure = api_app.state.settings.app.env == Environment.PROD
    first = await api_client.get(CSRF)
    assert first.status_code == 200
    assert first.headers["cache-control"] == "no-store"
    token = first.json()["csrf_token"]
    name = "__Host-csrf_token" if secure else "csrf_token"
    cookie = SimpleCookie(first.headers["set-cookie"])[name]
    assert cookie.value == token
    assert cookie["httponly"] is True
    assert bool(cookie["secure"]) is secure
    assert cookie["path"] == "/"
    assert cookie["domain"] == ""
    assert cookie["samesite"] == "lax"
    repeated = await api_client.get(CSRF)
    assert repeated.json() == first.json()
    assert not repeated.headers.get_list("set-cookie")
    rejected = await api_client.get(CSRF, headers={"Origin": OTHER_ORIGIN})
    assert rejected.status_code == 403
    assert "csrf_token" not in rejected.json()


@pytest.mark.parametrize("origin", [None, "null", OTHER_ORIGIN])
async def test_disallowed_origin_cannot_change_password(api_client, account_factory, login_account, origin):
    account = await account_factory()
    await login_account(account)
    token = (await api_client.get(CSRF)).json()["csrf_token"]
    headers = {"X-CSRF-Token": token}
    if origin is not None:
        headers["Origin"] = origin
    body = {"old_password": DEFAULT_TEST_PASSWORD, "new_password": "replacement-password"}
    request = api_client.build_request("POST", "/api/v1/users/me/password", headers=headers, json=body)

    rejected = await api_client.send(request)

    assert rejected.status_code == 403
    assert rejected.json()["error"] == "untrusted_origin"
    assert not rejected.headers.get_list("set-cookie")
    allowed = await api_client.post("/api/v1/users/me/password", json=body)
    assert allowed.status_code == 200


@pytest.mark.parametrize("state", ["missing_header", "wrong_header", "missing_cookie"])
async def test_csrf_check_runs_before_registering(api_client, mailbox, registration_payload, state):
    token = (await api_client.get(CSRF)).json()["csrf_token"]
    headers = {"Origin": ORIGIN}
    if state == "wrong_header":
        headers["X-CSRF-Token"] = ("1" if token[0] == "0" else "0") + token[1:]
    elif state == "missing_cookie":
        api_client.cookies.clear()
        headers["X-CSRF-Token"] = token
    path = "/api/v1/auth/register"
    request = api_client.build_request("POST", path, headers=headers, json=registration_payload)

    rejected = await api_client.send(request)

    assert rejected.status_code == 403
    assert rejected.json()["error"] == "invalid_csrf_token"
    assert not mailbox.messages
    assert (await api_client.post(path, json=registration_payload)).status_code == 202


async def test_cors_uses_configured_origins(api_client, registration_payload):
    trusted = "https://trusted.localhost"
    path = "/api/v1/auth/register"
    for origin, status in ((trusted, 200), (OTHER_ORIGIN, 400)):
        preflight = await api_client.options(
            path,
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "x-csrf-token, content-type",
            },
        )
        assert preflight.status_code == status
        assert preflight.headers.get("access-control-allow-origin") == (origin if status == 200 else None)
        if status == 400:
            assert preflight.json() == {"error": "cors_preflight_rejected", "message": "Disallowed CORS origin"}

    allowed = await api_client.post(path, headers={"Origin": trusted}, json=registration_payload)
    assert allowed.status_code == 202
    assert allowed.headers["access-control-allow-origin"] == trusted
    assert allowed.headers["access-control-allow-credentials"] == "true"
