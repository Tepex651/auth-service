"""HTTP integration scenarios for app.api.v1.routers.me."""

from datetime import timedelta
from http.cookies import SimpleCookie

import pytest

from tests.settings import DEFAULT_TEST_PASSWORD

from app.containers.enums import Environment

pytestmark = [pytest.mark.postgres, pytest.mark.asyncio(loop_scope="session")]


@pytest.mark.parametrize("role", ["user", "admin"])
async def test_profile_uses_cookie_identity_and_filters_secrets(api_client, account_factory, login_account, role):
    account = await account_factory(role=role)
    other = await account_factory()
    await login_account(account)

    response = await api_client.get("/api/v1/users/me", params={"user_id": str(other.id)})

    assert response.status_code == 200
    assert response.json()["id"] == str(account.id)
    assert response.json()["email"] == account.email
    assert response.json()["username"] == account.username
    assert response.json()["created_at"]
    assert response.json()["last_login_at"]
    assert response.json()["is_admin"] is (role == "admin")
    assert set(response.json()) == {"id", "email", "username", "created_at", "last_login_at", "is_admin"}


@pytest.mark.parametrize(("method", "path"), [("GET", "/api/v1/users/me"), ("POST", "/api/v1/users/me/password")])
@pytest.mark.parametrize(
    ("state", "status"),
    [
        ("missing", 401),
        ("invalid", 401),
        ("wrong-signature", 401),
        ("expired", 401),
        ("missing-sub", 401),
        ("invalid-sub", 401),
        ("deleted", 401),
        ("inactive", 403),
        ("unverified", 403),
    ],
)
async def test_me_rejects_invalid_sessions(
    api_client,
    account_factory,
    access_token_factory,
    account_state,
    delete_account,
    method,
    path,
    state,
    status,
):
    account = await account_factory()
    options = {}
    if state == "wrong-signature":
        options["signing_key"] = "different-signing-key-for-me-tests"
    elif state == "expired":
        options["ttl"] = timedelta(seconds=-10)
    elif state == "missing-sub":
        options["sub"] = None
    elif state == "invalid-sub":
        options["sub"] = "not-a-uuid"
    token = "invalid-token" if state == "invalid" else access_token_factory(account, **options)
    if state != "missing":
        api_client.cookies.set("access_token", token)
    # Change the account after issuing the token, so the request must use its
    # current state rather than trusting the state at token creation time.
    if state == "deleted":
        await delete_account(account)
    elif state == "inactive":
        await account_state(account, active=False)
    elif state == "unverified":
        await account_state(account, email_confirmed=False)
    new_password = "blocked-new-password"
    body = {"old_password": DEFAULT_TEST_PASSWORD, "new_password": new_password} if method == "POST" else None

    response = await api_client.request(method, path, json=body)

    assert response.status_code == status, response.text
    assert not response.headers.get_list("set-cookie")
    if status == 401:
        assert response.json()["error"] == "invalid_session"
    else:
        assert response.json()["error"] == "forbidden"
    if method == "POST" and state != "deleted":
        # Confirm through HTTP that a rejected password request didn't change
        # credentials. Restore only fixture-arranged account restrictions.
        if state == "inactive":
            await account_state(account, active=True)
        elif state == "unverified":
            await account_state(account, email_confirmed=True)
        api_client.cookies.clear()
        rejected = await api_client.post("/api/v1/auth/login", json={"login": account.email, "password": new_password})
        assert rejected.status_code == 401
        accepted = await api_client.post(
            "/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD}
        )
        assert accepted.status_code == 200
        assert accepted.cookies.get("access_token")


async def test_password_change_replaces_credentials_and_session(api_client, account_factory, login_account):
    account = await account_factory()
    other = await account_factory()
    logged_in = await login_account(account)
    old_refresh = logged_in.cookies["refresh_token"]

    response = await api_client.post(
        "/api/v1/users/me/password",
        json={"old_password": DEFAULT_TEST_PASSWORD, "new_password": "changed-password", "user_id": str(other.id)},
    )

    assert response.status_code == 200
    assert response.json() == {"message": "Password changed successfully"}
    assert response.cookies.get("access_token")
    assert response.cookies["refresh_token"] != old_refresh
    profile = await api_client.get("/api/v1/users/me")
    assert profile.status_code == 200
    assert profile.json()["id"] == str(account.id)
    api_client.cookies.clear()
    api_client.cookies.set("refresh_token", old_refresh)
    assert (await api_client.post("/api/v1/auth/refresh")).status_code == 401
    api_client.cookies.clear()
    denied = await api_client.post(
        "/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD}
    )
    assert denied.status_code == 401
    accepted = await api_client.post(
        "/api/v1/auth/login", json={"login": account.email, "password": "changed-password"}
    )
    assert accepted.status_code == 200
    # A user_id supplied in the body must not change another user's password.
    await login_account(other)
    assert (await api_client.get("/api/v1/users/me")).json()["id"] == str(other.id)


async def test_wrong_password_preserves_credentials_and_session(api_client, account_factory, login_account):
    account = await account_factory()
    logged_in = await login_account(account)

    response = await api_client.post(
        "/api/v1/users/me/password", json={"old_password": "wrong", "new_password": "changed-password"}
    )

    assert response.status_code == 401
    assert response.json()["error"] == "invalid_current_password"
    assert not response.headers.get_list("set-cookie")
    assert api_client.cookies.get("refresh_token") == logged_in.cookies["refresh_token"]
    assert (await api_client.get("/api/v1/users/me")).status_code == 200
    assert (await api_client.post("/api/v1/auth/refresh")).status_code == 200
    denied = await api_client.post("/api/v1/auth/login", json={"login": account.email, "password": "changed-password"})
    assert denied.status_code == 401
    await login_account(account)


@pytest.mark.parametrize("api_app", [Environment.DEV, Environment.PROD], indirect=True)
async def test_password_change_cookie_attributes(api_client, api_app, account_factory, login_account, test_settings):
    secure = api_app.state.settings.app.env == Environment.PROD
    account = await account_factory()
    await login_account(account)

    response = await api_client.post(
        "/api/v1/users/me/password", json={"old_password": DEFAULT_TEST_PASSWORD, "new_password": "changed-password"}
    )

    assert response.status_code == 200
    cookies = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookies.load(header)
    assert set(cookies) == {"access_token", "refresh_token"}
    for name, ttl in (
        ("access_token", test_settings.token.access_ttl),
        ("refresh_token", test_settings.token.refresh_ttl),
    ):
        cookie = cookies[name]
        assert cookie.value
        assert cookie["httponly"] is True
        assert cookie["samesite"] == "lax"
        assert cookie["path"] == "/"
        assert cookie["domain"] == ""
        assert int(cookie["max-age"]) == int(ttl.total_seconds())
        assert bool(cookie["secure"]) is secure
    assert (await api_client.get("/api/v1/users/me")).status_code == 200
