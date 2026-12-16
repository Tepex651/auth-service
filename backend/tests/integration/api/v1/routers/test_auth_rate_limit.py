from asyncio import gather
from contextlib import AsyncExitStack
from secrets import token_urlsafe

import pytest
import pytest_asyncio
from httpx import ASGITransport
from redis.asyncio import Redis
from redis.exceptions import ConnectionError

from tests.settings import DEFAULT_TEST_PASSWORD

from app.api.dependencies.service import get_email_notification
from app.containers.enums import ChallengeType
from app.db.session import get_db_session
from app.exceptions.user import UserNotFound
from app.notification.email_notification import EmailNotification
from app.service.user_service import UserService
from tests.browser_client import BrowserClient

pytestmark = [pytest.mark.postgres, pytest.mark.asyncio(loop_scope="session")]
AUTH = "/api/v1/auth"


@pytest_asyncio.fixture(loop_scope="session")
async def rate_limited_backends(api_app, mailbox):
    from app.main import create_app

    settings = api_app.state.settings
    limits = settings.auth_rate_limit.model_copy(
        update={
            "login_ip_email_attempts": 2,
            "mfa_challenge_attempts": 2,
            "mfa_account_attempts": 3,
            "refresh_family_attempts": 2,
            "reset_email_attempts": 1,
            "reset_challenge_attempts": 2,
        }
    )
    token = settings.token.model_copy(update={"secret_key": token_urlsafe(32)})
    settings = settings.model_copy(update={"auth_rate_limit": limits, "token": token})
    first_app, second_app = create_app(settings), create_app(settings)
    async with AsyncExitStack() as stack:
        for app in (first_app, second_app):
            if get_db_session in api_app.dependency_overrides:
                app.dependency_overrides[get_db_session] = api_app.dependency_overrides[get_db_session]
            app.dependency_overrides[get_email_notification] = lambda: EmailNotification(
                email_client=mailbox, public_base_url=settings.app.public_base_url
            )
            await stack.enter_async_context(app.router.lifespan_context(app))

        async def connect(app, ip):
            client = await stack.enter_async_context(
                BrowserClient(
                    transport=ASGITransport(app=app, client=(ip, 40000)),
                    base_url="https://auth.localhost",
                )
            )
            await client.get(f"{AUTH}/csrf")
            return client

        first = await connect(first_app, "192.0.2.10")
        second = await connect(second_app, "192.0.2.10")
        other_ip = await connect(second_app, "192.0.2.20")
        yield first, second, other_ip


def assert_throttled(response, window):
    assert response.status_code == 429
    assert response.json() == {"error": "rate_limit_exceeded", "message": "Too many attempts"}
    assert 1 <= int(response.headers["Retry-After"]) <= window


@pytest.mark.usefixtures("concurrent_session_factory")
async def test_login_limits_are_shared_across_backends(rate_limited_backends):
    first, second, other_ip = rate_limited_backends
    body = {"login": "rate-limit-login@example.com", "password": "wrong-password"}
    responses = await gather(*(client.post(f"{AUTH}/login", json=body) for client in (first, second, first, second)))
    assert sorted(response.status_code for response in responses) == [401, 401, 429, 429]
    for response in responses:
        if response.status_code == 429:
            assert_throttled(response, 300)
        else:
            assert response.json()["error"] == "invalid_credentials"

    normalized_login = {**body, "login": f" {body['login'].upper()} "}
    assert_throttled(await first.post(f"{AUTH}/login", json=normalized_login), 300)

    response = await first.post(f"{AUTH}/login", json={**body, "login": "other-login@example.com"})
    assert response.status_code == 401
    response = await second.post(f"{AUTH}/login", json={**body, "login": "next-login@example.com"})
    assert response.status_code == 401
    assert (await other_ip.post(f"{AUTH}/login", json=body)).status_code == 401


async def test_mfa_challenge_and_account_limits_are_shared_across_backends(
    rate_limited_backends, mfa_account, issue_challenge
):
    first, second, other_ip = rate_limited_backends
    account, _ = mfa_account

    async def new_payload():
        return {"challenge_token": await issue_challenge(account, ChallengeType.LOGIN), "code": "invalid-code"}

    payload = await new_payload()
    for client in (first, second):
        response = await client.post(f"{AUTH}/mfa/verify", json=payload)
        assert response.status_code == 400
        assert response.json()["error"] == "invalid_mfa_code"
    assert_throttled(await other_ip.post(f"{AUTH}/mfa/verify", json=payload), 120)

    assert (await first.post(f"{AUTH}/mfa/verify", json=await new_payload())).status_code == 400
    assert_throttled(await second.post(f"{AUTH}/mfa/verify", json=await new_payload()), 300)


async def test_refresh_limit_follows_family_across_rotation_and_backends(
    rate_limited_backends, account_factory, login_account
):
    first, second, _ = rate_limited_backends
    account = await account_factory()
    original = (await login_account(account)).cookies["refresh_token"]
    other_family = (await login_account(account)).cookies["refresh_token"]

    async def refresh(client, token):
        client.cookies.clear()
        client.cookies.set("refresh_token", token)
        return await client.post(f"{AUTH}/refresh")

    current = original
    for client in (first, second):
        response = await refresh(client, current)
        assert response.status_code == 200
        assert response.json() == {"message": "Authentication successful"}
        assert response.cookies["refresh_token"] != current
        current = response.cookies["refresh_token"]

    blocked = await refresh(first, current)
    assert_throttled(blocked, 60)
    assert not blocked.headers.get_list("set-cookie")
    assert (await refresh(second, other_family)).status_code == 200

    # A replay still revokes the family, even when it has exhausted its budget.
    replay = await refresh(second, original)
    assert replay.status_code == 401
    assert replay.json()["error"] == "invalid_session"
    assert (await refresh(first, current)).status_code == 401


async def test_reset_email_limit_keeps_response_and_existing_link(
    rate_limited_backends, account_factory, email_token, mailbox
):
    first, second, other_ip = rate_limited_backends
    account = await account_factory()
    mailbox.messages.clear()
    path = f"{AUTH}/reset-password"

    sent = await first.post(path, json={"email": account.email})
    throttled = await other_ip.post(path, json={"email": account.email})
    unknown = await second.post(path, json={"email": "unknown-reset@example.com"})
    throttled_unknown = await first.post(path, json={"email": "unknown-reset@example.com"})
    for response in (sent, throttled, unknown, throttled_unknown):
        assert response.status_code == 200
        assert response.content == sent.content
        assert "Retry-After" not in response.headers
    assert len(mailbox.messages) == 1

    token = email_token(account.email, "Reset your password")
    body = {"token": token, "new_password": "new-password", "confirm_password": "new-password"}
    confirmed = await second.post(f"{path}/confirm", json=body)
    assert confirmed.status_code == 200
    assert confirmed.json() == {"message": "Password reset successfully. You can now sign in with your new password."}


async def test_reset_challenge_limit_survives_rollback_and_is_shared(
    rate_limited_backends, account_factory, issue_challenge, mocker
):
    first, second, other_ip = rate_limited_backends
    account = await account_factory()
    path = f"{AUTH}/reset-password/confirm"
    token = await issue_challenge(account, ChallengeType.PASSWORD_RESET)
    body = {"token": token, "new_password": "new-password", "confirm_password": "new-password"}
    set_password = mocker.patch.object(UserService, "set_password", side_effect=UserNotFound)
    for client in (first, second):
        response = await client.post(path, json=body)
        assert response.status_code == 404
        assert response.json()["error"] == "user_not_found"
    assert_throttled(await other_ip.post(path, json=body), 600)
    assert set_password.await_count == 2
    mocker.stop(set_password)

    fresh_token = await issue_challenge(account, ChallengeType.PASSWORD_RESET)
    response = await second.post(path, json={**body, "token": fresh_token})
    assert response.status_code == 200


async def test_redis_outage_only_blocks_limited_operations(
    api_client, account_factory, login_account, issue_challenge, mocker
):
    account = await account_factory()
    assert (await login_account(account)).status_code == 200
    challenge = await issue_challenge(account, ChallengeType.LOGIN)
    reset_challenge = await issue_challenge(account, ChallengeType.PASSWORD_RESET)
    mocker.patch.object(Redis, "eval", side_effect=ConnectionError)

    requests = [
        (f"{AUTH}/login", {"login": account.email, "password": DEFAULT_TEST_PASSWORD}),
        (f"{AUTH}/mfa/verify", {"challenge_token": challenge, "code": "000000"}),
        (f"{AUTH}/refresh", None),
        (f"{AUTH}/reset-password", {"email": account.email}),
        (
            f"{AUTH}/reset-password/confirm",
            {"token": reset_challenge, "new_password": "new-password", "confirm_password": "new-password"},
        ),
    ]
    for path, body in requests:
        response = await api_client.post(path, json=body)
        assert response.status_code == 503
        assert response.json()["error"] == "rate_limit_unavailable"
        assert not response.headers.get_list("set-cookie")

    invalid_mfa = await api_client.post(f"{AUTH}/mfa/verify", json={"challenge_token": "invalid", "code": "000000"})
    assert invalid_mfa.status_code == 400
    assert invalid_mfa.json()["error"] == "token_format_invalid"
    assert (await api_client.get("/api/v1/users/me")).status_code == 200
