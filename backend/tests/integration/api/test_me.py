from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies.service import get_auth_service, get_settings_dep, get_token_service, get_user_service
from app.api.exceptions import domain_exception_handler
from app.api.v1.routers.me import router
from app.containers.auth import AuthTokens, GeneratedToken
from app.containers.enums import Environment
from app.exceptions.base import DomainException
from app.exceptions.user import InvalidCurrentPassword, UserNotFound
from app.service.token_service import TokenService


@pytest.fixture
def me_api():
    user = SimpleNamespace(
        id=uuid4(),
        username="member",
        email="member@example.com",
        active=True,
        email_confirmed=True,
        is_admin=False,
        hashed_password="must-not-be-returned",
        created_at=datetime.now(UTC),
        last_login_at=None,
    )
    token_service = TokenService(
        secret_key="test-signing-key-for-me-endpoints-only",
        jwt_algorithm="HS256",
        refresh_token_ttl=timedelta(days=7),
        access_token_ttl=timedelta(minutes=5),
        token_repository=Mock(),
        token_codec=Mock(),
    )
    user_service = Mock(get_user=AsyncMock(return_value=user))
    auth_service = Mock(
        change_password=AsyncMock(
            return_value=AuthTokens(
                access_token=GeneratedToken("new-access", 300),
                refresh_token=GeneratedToken("new-refresh", 604800),
            )
        )
    )
    settings = SimpleNamespace(app=SimpleNamespace(env=Environment.TEST))
    app = FastAPI()
    app.add_exception_handler(DomainException, domain_exception_handler)
    app.include_router(router, prefix="/api")
    app.dependency_overrides[get_token_service] = lambda: token_service
    app.dependency_overrides[get_user_service] = lambda: user_service
    app.dependency_overrides[get_auth_service] = lambda: auth_service
    app.dependency_overrides[get_settings_dep] = lambda: settings
    with TestClient(app, base_url="https://testserver") as client:
        client.cookies.set("access_token", token_service.issue_access_token(user_id=user.id, is_admin=False).value)
        yield SimpleNamespace(
            client=client,
            user=user,
            user_service=user_service,
            auth_service=auth_service,
            settings=settings,
            token_service=token_service,
        )


def test_get_me_uses_session_identity_and_filters_secrets(me_api):
    response = me_api.client.get("/api/v1/users/me", params={"user_id": str(uuid4())})

    assert response.status_code == 200
    assert response.json() == {
        "id": str(me_api.user.id),
        "username": "member",
        "email": "member@example.com",
        "created_at": me_api.user.created_at.isoformat().replace("+00:00", "Z"),
        "last_login_at": None,
    }
    me_api.user_service.get_user.assert_awaited_once_with(me_api.user.id)


@pytest.mark.parametrize("path", ["/api/v1/users/me", "/api/v1/users/me/password"])
@pytest.mark.parametrize("session", ["missing", "invalid", "expired", "deleted", "inactive", "unverified"])
def test_me_rejects_invalid_sessions(me_api, path, session):
    expected_status = 401
    if session == "missing":
        me_api.client.cookies.clear()
    elif session == "invalid":
        me_api.client.cookies.set("access_token", "invalid-token")
    elif session == "expired":
        me_api.token_service.access_token_ttl = timedelta(seconds=-10)
        expired = me_api.token_service.issue_access_token(user_id=me_api.user.id, is_admin=False)
        me_api.client.cookies.set("access_token", expired.value)
    elif session == "deleted":
        me_api.user_service.get_user.side_effect = UserNotFound()
    elif session == "inactive":
        me_api.user.active = False
        expected_status = 403
    elif session == "unverified":
        me_api.user.email_confirmed = False
        expected_status = 403

    if path.endswith("/password"):
        response = me_api.client.post(path, json={"old_password": "old-password", "new_password": "new-password"})
    else:
        response = me_api.client.get(path)

    assert response.status_code == expected_status
    me_api.auth_service.change_password.assert_not_awaited()
    if session in {"missing", "invalid", "expired", "deleted"}:
        assert response.json()["error"] == "invalid_session"
    if session in {"missing", "invalid", "expired"}:
        me_api.user_service.get_user.assert_not_awaited()


@pytest.mark.parametrize("environment", [Environment.TEST, Environment.PROD])
def test_change_password_uses_session_identity_and_updates_cookies(me_api, environment):
    me_api.settings.app.env = environment
    response = me_api.client.post(
        "/api/v1/users/me/password",
        json={"old_password": "old-password", "new_password": "new-password", "user_id": str(uuid4())},
    )

    assert response.status_code == 200
    assert response.json() == {"message": "Password changed successfully"}
    arguments = me_api.auth_service.change_password.await_args.kwargs
    assert arguments["user_id"] == me_api.user.id
    assert arguments["old_password"].get_secret_value() == "old-password"
    assert arguments["new_password"].get_secret_value() == "new-password"
    assert response.cookies["access_token"] == "new-access"
    assert response.cookies["refresh_token"] == "new-refresh"
    cookies = response.headers.get_list("set-cookie")
    assert len(cookies) == 2
    for cookie in cookies:
        assert "HttpOnly" in cookie
        assert "SameSite=lax" in cookie
        assert "Path=/" in cookie
        assert ("Secure" in cookie) == (environment == Environment.PROD)
    assert "Max-Age=300;" in cookies[0]
    assert "Max-Age=604800;" in cookies[1]


def test_wrong_current_password_does_not_replace_cookies(me_api):
    me_api.auth_service.change_password.side_effect = InvalidCurrentPassword()
    response = me_api.client.post(
        "/api/v1/users/me/password", json={"old_password": "wrong-password", "new_password": "new-password"}
    )

    assert response.status_code == 401
    assert response.json()["error"] == "invalid_current_password"
    assert not response.headers.get_list("set-cookie")
