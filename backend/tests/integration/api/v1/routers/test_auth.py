"""HTTP scenarios for app.api.v1.routers.auth, backed by a real test database."""

from asyncio import Barrier, Event as AsyncEvent, create_task, gather, sleep, wait_for
from datetime import timedelta
from http.cookies import SimpleCookie
from threading import Event
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from aiosmtplib.errors import SMTPConnectError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import QueuePool

from tests.settings import DEFAULT_TEST_PASSWORD

from app.containers.enums import ChallengeType, Environment
from app.db import session as db
from app.db.models.challenge import Challenge
from app.repository.challenge import ChallengeRepository
from app.repository.mfa.user_mfa import UserMFARepository
from app.repository.token import TokenRepository
from app.security.hasher import SecureHasher

pytestmark = [pytest.mark.postgres, pytest.mark.asyncio(loop_scope="session")]
REGISTER_URL = "/api/v1/auth/register"


def credentials(payload):
    return {"login": payload["email"], "password": payload["password"]}


async def test_framework_errors_use_the_api_error_contract(api_client):
    unknown = await api_client.get("/api/v1/unknown")
    assert unknown.status_code == 404
    assert unknown.json() == {"error": "not_found", "message": "Not Found"}

    wrong_method = await api_client.get(REGISTER_URL)
    assert wrong_method.status_code == 405
    assert wrong_method.headers["allow"] == "POST"
    assert wrong_method.json() == {"error": "method_not_allowed", "message": "Method Not Allowed"}

    openapi = (await api_client.get("/openapi.json")).json()
    responses = openapi["paths"][REGISTER_URL]["post"]["responses"]
    assert responses["default"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorResponse"
    }


async def test_registration_confirmation_login_and_profile(api_client, mailbox, email_token, registration_payload):
    response = await api_client.post(REGISTER_URL, json=registration_payload)
    assert response.status_code == 202
    assert response.json() == {"message": "Check your email to verify", "email": registration_payload["email"]}
    assert not response.headers.get_list("set-cookie")
    assert len(mailbox.messages) == 1
    assert str(mailbox.messages[0]["To"]) == registration_payload["email"]
    assert mailbox.messages[0]["Subject"] == "Verify your email address"
    assert (await api_client.post("/api/v1/auth/login", json=credentials(registration_payload))).status_code == 403
    token = email_token(registration_payload["email"], "Verify your email address")
    confirmed = await api_client.get("/api/v1/auth/confirm-email", params={"token": token})
    assert confirmed.status_code == 201
    body = credentials(registration_payload)
    legacy = {"email": body["login"], "password": body["password"]}
    assert (await api_client.post("/api/v1/auth/login", json=legacy)).status_code == 422
    invalid = await api_client.post("/api/v1/auth/login", json={**body, "login": "directory-user"})
    assert invalid.status_code == 422
    local_part, domain = body["login"].rsplit("@", 1)
    login = await api_client.post("/api/v1/auth/login", json={**body, "login": f" {local_part}@{domain.upper()} "})
    assert login.status_code == 200
    assert login.cookies.get("access_token")
    assert login.cookies.get("refresh_token")
    profile = await api_client.get("/api/v1/users/me")
    assert profile.status_code == 200
    assert profile.json()["email"] == registration_payload["email"]
    assert profile.json()["username"] == registration_payload["username"]
    assert "hashed_password" not in profile.json()
    replay = await api_client.get("/api/v1/auth/confirm-email", params={"token": token})
    assert replay.status_code == 400
    assert replay.json()["error"] == "challenge_already_consumed"


async def test_email_confirmation_link_opens_the_frontend_and_api_confirms_email(
    api_client, mailbox, registration_payload
):
    assert (await api_client.post(REGISTER_URL, json=registration_payload)).status_code == 202
    link = urlsplit(mailbox.messages[0].get_content().strip().split()[-1])
    assert link.path == "/confirm-email"
    token = parse_qs(link.query)["token"][0]
    headers = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
    confirmed = await api_client.get("/api/v1/auth/confirm-email", params={"token": token}, headers=headers)
    assert confirmed.status_code == 201
    assert "location" not in confirmed.headers
    assert "vary" not in confirmed.headers
    assert not confirmed.headers.get_list("set-cookie")
    assert (await api_client.post("/api/v1/auth/login", json=credentials(registration_payload))).status_code == 200

    reused = await api_client.get("/api/v1/auth/confirm-email", params={"token": token}, headers=headers)
    assert reused.status_code == 400
    assert reused.json()["error"] == "challenge_already_consumed"


async def test_registration_cannot_assign_privileges_from_request(api_client, email_token, registration_payload):
    payload = dict(
        registration_payload,
        role_name="admin",
        role="admin",
        role_id=1,
        is_admin=True,
        email_confirmed=True,
        mfa_enabled=True,
    )
    assert (await api_client.post(REGISTER_URL, json=payload)).status_code == 202
    assert (await api_client.post("/api/v1/auth/login", json=credentials(payload))).status_code == 403
    token = email_token(payload["email"], "Verify your email address")
    assert (await api_client.get("/api/v1/auth/confirm-email", params={"token": token})).status_code == 201
    login = await api_client.post("/api/v1/auth/login", json=credentials(payload))
    assert login.status_code == 200
    assert login.cookies.get("access_token")
    profile = await api_client.get("/api/v1/users/me")
    assert profile.status_code == 200
    assert (await api_client.get(f"/api/v1/users/{profile.json()['id']}")).status_code == 403


async def test_duplicate_registration_does_not_replace_original_account(
    api_client, mailbox, email_token, registration_payload, user_payload_factory
):
    assert (await api_client.post(REGISTER_URL, json=registration_payload)).status_code == 202
    payload = user_payload_factory(email=registration_payload["email"], password="different-registration-password")
    response = await api_client.post(REGISTER_URL, json=payload)
    assert response.status_code == 409, response.text
    assert response.json()["error"] == "user_already_exists"
    assert len(mailbox.messages) == 1
    assert not response.headers.get_list("set-cookie")
    token = email_token(registration_payload["email"], "Verify your email address")
    assert (await api_client.get("/api/v1/auth/confirm-email", params={"token": token})).status_code == 201
    assert (await api_client.post("/api/v1/auth/login", json=credentials(registration_payload))).status_code == 200


async def test_accounts_with_same_username_can_register_and_log_in(
    api_client, email_token, registration_payload, user_payload_factory
):
    second = user_payload_factory(username=registration_payload["username"], password="second-account-password")
    for payload in (registration_payload, second):
        registered = await api_client.post(REGISTER_URL, json=payload)
        assert registered.status_code == 202, registered.text

    user_ids = set()
    for payload in (registration_payload, second):
        token = email_token(payload["email"], "Verify your email address")
        confirmed = await api_client.get("/api/v1/auth/confirm-email", params={"token": token})
        assert confirmed.status_code == 201, confirmed.text

        api_client.cookies.clear()
        login = await api_client.post("/api/v1/auth/login", json=credentials(payload))
        assert login.status_code == 200, login.text
        profile = await api_client.get("/api/v1/users/me")
        assert profile.status_code == 200, profile.text
        user = profile.json()
        assert user["email"] == payload["email"]
        assert user["username"] == payload["username"]
        user_ids.add(user["id"])

    assert len(user_ids) == 2


@pytest.mark.parametrize(
    "change",
    [{"email": "invalid-email"}, {"password": "abc"}, {"username": None}, {"password": "invalid\x00password"}],
    ids=["invalid-email", "short-password", "null-username", "null-byte-password"],
)
async def test_invalid_registration_does_not_reserve_account(api_client, mailbox, registration_payload, change):
    response = await api_client.post(REGISTER_URL, json=dict(registration_payload, **change))
    assert response.status_code == 422
    assert mailbox.messages == []
    assert not response.headers.get_list("set-cookie")
    assert (await api_client.post(REGISTER_URL, json=registration_payload)).status_code == 202
    assert len(mailbox.messages) == 1


@pytest.mark.parametrize("field", ["username", "email"])
@pytest.mark.parametrize("length", [50, 51])
async def test_registration_field_length_matches_database(
    api_client, mailbox, email_token, user_payload_factory, field, length
):
    domain = "@example.com"
    value = "я" * length if field == "username" else "a" * (length - len(domain)) + domain
    payload = user_payload_factory(**{field: value})

    response = await api_client.post(REGISTER_URL, json=payload)

    if length == 51:
        assert response.status_code == 422, response.text
        error = response.json()
        assert error["error"] == "validation_error"
        assert [detail["field"] for detail in error["details"]] == [field]
        assert mailbox.messages == []
        return

    assert response.status_code == 202, response.text
    token = email_token(payload["email"], "Verify your email address")
    assert (await api_client.get("/api/v1/auth/confirm-email", params={"token": token})).status_code == 201
    assert (await api_client.post("/api/v1/auth/login", json=credentials(payload))).status_code == 200
    profile = await api_client.get("/api/v1/users/me")
    assert profile.status_code == 200
    assert profile.json()[field] == value


@pytest.mark.parametrize(
    ("password", "reason"),
    [
        pytest.param("", "minimum 4 characters", id="empty"),
        pytest.param("abc", "minimum 4 characters", id="below-minimum"),
        pytest.param("abcd", None, id="minimum"),
        pytest.param("ab\x00cd", "Invalid characters in password", id="null-byte"),
        pytest.param("a" * 72, None, id="ascii-at-limit"),
        pytest.param("a" * 73, "maximum 72 bytes in UTF-8", id="ascii-over-limit"),
        pytest.param("я" * 36, None, id="cyrillic-at-limit"),
        pytest.param("я" * 36 + "a", "maximum 72 bytes in UTF-8", id="cyrillic-over-limit"),
        pytest.param("🔑" * 18, None, id="emoji-at-limit"),
        pytest.param("🔑" * 18 + "a", "maximum 72 bytes in UTF-8", id="emoji-over-limit"),
    ],
)
@pytest.mark.parametrize("operation", ["register", "change", "reset"])
async def test_new_password_policy(
    api_client,
    account_factory,
    login_account,
    email_token,
    registration_payload,
    operation,
    password,
    reason,
):
    if operation == "register":
        email = registration_payload["email"]
        response = await api_client.post(REGISTER_URL, json=dict(registration_payload, password=password))
    else:
        account = await account_factory()
        email = account.email
        if operation == "change":
            await login_account(account)
            response = await api_client.post(
                "/api/v1/users/me/password", json={"old_password": DEFAULT_TEST_PASSWORD, "new_password": password}
            )
        else:
            assert (await api_client.post("/api/v1/auth/reset-password", json={"email": email})).status_code == 200
            token = email_token(email, "Reset your password")
            response = await api_client.post(
                "/api/v1/auth/reset-password/confirm",
                json={"token": token, "new_password": password, "confirm_password": password},
            )
    if reason is not None:
        assert response.status_code == 422, response.text
        error = response.json()
        assert error["error"] == "validation_error"
        field = "password" if operation == "register" else "new_password"
        assert error["details"][0]["field"] == field
        assert reason in error["details"][0]["message"]
        return

    assert response.status_code == (202 if operation == "register" else 200), response.text
    if operation == "register":
        token = email_token(email, "Verify your email address")
        assert (await api_client.get("/api/v1/auth/confirm-email", params={"token": token})).status_code == 201

    api_client.cookies.clear()
    login = await api_client.post("/api/v1/auth/login", json={"login": email, "password": password})
    assert login.status_code == 200, login.text


@pytest.mark.parametrize("old_password", ["", "abc"], ids=["empty", "short"])
async def test_legacy_password_can_log_in_and_be_changed(
    api_client, account_factory, account_state, test_settings, old_password
):
    account = await account_factory()
    hasher = SecureHasher(test_settings.app.bcrypt_cost)
    await account_state(account, hashed_password=hasher.hash(old_password))

    login = await api_client.post("/api/v1/auth/login", json={"login": account.email, "password": old_password})
    assert login.status_code == 200, login.text

    changed = await api_client.post(
        "/api/v1/users/me/password", json={"old_password": old_password, "new_password": "replacement-password"}
    )
    assert changed.status_code == 200, changed.text


async def test_smtp_failure_allows_registration_retry(api_client, mailbox, registration_payload):
    mailbox.error = RuntimeError("Simulated SMTP outage")
    response = await api_client.post(REGISTER_URL, json=registration_payload)
    assert response.status_code == 500
    assert mailbox.messages == []
    assert not response.headers.get_list("set-cookie")
    mailbox.error = None
    retry = await api_client.post(REGISTER_URL, json=registration_payload)
    assert retry.status_code == 202
    assert len(mailbox.messages) == 1


@pytest.mark.parametrize("state", ["unknown", "tampered", "expired"])
async def test_confirm_email_rejects_invalid_challenge(
    api_client, email_token, registration_payload, expire_token, state
):
    assert (await api_client.post(REGISTER_URL, json=registration_payload)).status_code == 202
    token = email_token(registration_payload["email"], "Verify your email address")
    selector, validator = token.split(".")
    if state == "unknown":
        token = f"unknown-selector.{validator}"
    elif state == "tampered":
        token = f"{selector}.{validator}x"
    else:
        await expire_token(token, challenge=True)
    response = await api_client.get("/api/v1/auth/confirm-email", params={"token": token})
    assert response.status_code == (404 if state == "unknown" else 400)
    assert (await api_client.post("/api/v1/auth/login", json=credentials(registration_payload))).status_code == 403
    if state != "expired":
        valid = email_token(registration_payload["email"], "Verify your email address")
        assert (await api_client.get("/api/v1/auth/confirm-email", params={"token": valid})).status_code == 201


async def test_login_creates_working_session(api_client, account_factory, login_account):
    account = await account_factory()
    response = await login_account(account)
    assert response.json() == {"message": "Authentication successful"}
    for cookie in response.headers.get_list("set-cookie"):
        assert "HttpOnly" in cookie
        assert "SameSite=lax" in cookie
    profile = await api_client.get("/api/v1/users/me")
    assert profile.status_code == 200
    assert profile.json()["id"] == str(account.id)
    assert profile.json()["last_login_at"] is not None


async def test_login_unknown_email_and_wrong_password_have_same_public_error(api_client, account_factory):
    account = await account_factory()
    wrong = await api_client.post("/api/v1/auth/login", json={"login": account.email, "password": "wrong-password"})
    unknown = await api_client.post(
        "/api/v1/auth/login", json={"login": "unknown@example.com", "password": "wrong-password"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert not wrong.headers.get_list("set-cookie")
    assert not unknown.headers.get_list("set-cookie")


@pytest.mark.usefixtures("concurrent_session_factory")
@pytest.mark.parametrize(
    ("path", "error"),
    [("/api/v1/auth/login", "invalid_credentials"), ("/api/v1/users/me/password", "invalid_current_password")],
)
async def test_bcrypt_queue_leaves_database_connections_for_other_routes(
    api_client, api_app, account_factory, login_account, monkeypatch, path, error
):
    account = await account_factory()
    assert (await login_account(account)).status_code == 200

    engine = db.engine
    assert engine is not None
    pool = engine.pool
    assert isinstance(pool, QueuePool)
    hasher = api_app.state.hasher
    slots = hasher.capacity_statistics().total_tokens
    request_count = pool.size() + api_app.state.settings.db.connection_max_overflow + 5
    release_worker = Event()
    release_rollback = AsyncEvent()
    verify = SecureHasher.verify
    rollback = AsyncSession.rollback
    pending_rollbacks = 0

    def hold_bcrypt_worker(hasher, secret, hashed):
        if not release_worker.wait(timeout=10):
            raise TimeoutError("Test did not release bcrypt workers")
        return verify(hasher, secret, hashed)

    async def hold_rollback(session):
        nonlocal pending_rollbacks
        pending_rollbacks += 1
        try:
            await release_rollback.wait()
            await rollback(session)
        finally:
            pending_rollbacks -= 1

    monkeypatch.setattr(SecureHasher, "verify", hold_bcrypt_worker)
    monkeypatch.setattr(AsyncSession, "rollback", hold_rollback)
    if path.endswith("/login"):
        body = {"login": account.email, "password": "wrong-password"}
    else:
        body = {"old_password": "wrong-password", "new_password": "changed-password"}
    attempts = [create_task(api_client.post(path, json=body)) for _ in range(request_count)]

    async def wait_for_queue():
        while hasher.capacity_statistics().tasks_waiting < request_count - slots or pool.checkedout() < slots:
            await sleep(0.005)

    async def wait_for_rollbacks():
        while pending_rollbacks < slots:
            await sleep(0.005)

    try:
        await wait_for(wait_for_queue(), timeout=5)
        assert pool.checkedout() == slots
        assert all(not attempt.done() for attempt in attempts)
        profile = await wait_for(api_client.get("/api/v1/users/me"), timeout=2)
        assert profile.status_code == 200
        assert profile.json()["id"] == str(account.id)
        assert pool.checkedout() == slots

        release_worker.set()
        await wait_for(wait_for_rollbacks(), timeout=5)
        assert hasher.capacity_statistics().tasks_waiting == request_count - slots
        assert pool.checkedout() == slots
    finally:
        release_worker.set()
        release_rollback.set()
        responses = await wait_for(gather(*attempts), timeout=10)

    assert all(response.status_code == 401 and response.json()["error"] == error for response in responses)
    assert pool.checkedout() == 0


@pytest.mark.parametrize("state", ["disabled", "unverified"])
async def test_login_rejects_unavailable_account(api_client, account_factory, state):
    account = await account_factory(active=state != "disabled", email_confirmed=state != "unverified")
    response = await api_client.post(
        "/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD}
    )
    assert response.status_code == 403
    assert not response.headers.get_list("set-cookie")
    assert (await api_client.get("/api/v1/users/me")).status_code == 401


@pytest.mark.parametrize("api_app", [Environment.DEV, Environment.PROD], indirect=True)
async def test_refresh_issues_working_session(api_client, api_app, account_factory, login_account):
    secure = api_app.state.settings.app.env == Environment.PROD
    account = await account_factory()
    first = await login_account(account)
    refreshed = await api_client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200
    assert refreshed.cookies.get("access_token")
    assert refreshed.cookies["refresh_token"] != first.cookies["refresh_token"]
    for response in (first, refreshed):
        assert {cookie.name: cookie.secure for cookie in response.cookies.jar} == {
            "access_token": secure,
            "refresh_token": secure,
        }
    profile = await api_client.get("/api/v1/users/me")
    assert profile.status_code == 200
    assert profile.json()["id"] == str(account.id)


@pytest.mark.parametrize("with_mfa", [False, True], ids=["password", "mfa"])
async def test_refresh_restores_session_after_access_token_expiry(
    api_client, account_factory, login_account, mfa_account, access_token_factory, totp_clock, with_mfa
):
    if with_mfa:
        account, secret = mfa_account
    else:
        account = await account_factory()
        await login_account(account)
    refresh_token = api_client.cookies["refresh_token"]
    api_client.cookies.delete("access_token")
    api_client.cookies.set("access_token", access_token_factory(account, ttl=timedelta(seconds=-10)))
    expired = await api_client.get("/api/v1/users/me")
    assert expired.status_code == 401
    assert expired.json()["error"] == "invalid_session"
    api_client.cookies.delete("access_token")

    restored = await api_client.post("/api/v1/auth/refresh")
    assert restored.status_code == 200
    if with_mfa:
        assert not restored.headers.get_list("set-cookie")
        restored = await api_client.post(
            "/api/v1/auth/mfa/verify",
            json={"challenge_token": restored.json()["challenge_token"], "code": totp_clock.code(secret)},
        )
        assert restored.status_code == 200
    assert restored.cookies.get("access_token")
    assert restored.cookies["refresh_token"] != refresh_token
    profile = await api_client.get("/api/v1/users/me")
    assert profile.status_code == 200
    assert profile.json()["id"] == str(account.id)


async def test_refresh_rejects_old_token_after_rotation(api_client, account_factory, login_account):
    account = await account_factory()
    other_session = await login_account(account)
    first = await login_account(account)

    async def refresh(token):
        api_client.cookies.clear()
        api_client.cookies.set("refresh_token", token)
        return await api_client.post("/api/v1/auth/refresh")

    old = first.cookies["refresh_token"]
    rotated = await api_client.post("/api/v1/auth/refresh")
    assert rotated.status_code == 200
    selector = old.split(".", 1)[0]
    assert (await refresh(f"{selector}.{uuid4().hex}")).status_code == 401
    newest = await refresh(rotated.cookies["refresh_token"])
    assert newest.status_code == 200

    replayed = await refresh(old)
    assert replayed.status_code == 401
    assert replayed.json()["error"] == "invalid_session"
    assert not replayed.headers.get_list("set-cookie")
    assert (await refresh(newest.cookies["refresh_token"])).status_code == 401
    assert (await refresh(other_session.cookies["refresh_token"])).status_code == 200


@pytest.mark.usefixtures("concurrent_session_factory")
async def test_concurrent_refresh_revokes_the_rotated_family(api_client, account_factory, login_account, monkeypatch):
    await login_account(await account_factory())
    original = TokenRepository.get_by_selector
    barrier = Barrier(2)
    reads = 0

    async def synchronize_first_reads(self, selector):
        nonlocal reads
        token = await original(self, selector)
        reads += 1
        if reads <= 2:
            await wait_for(barrier.wait(), timeout=5)
        return token

    with monkeypatch.context() as patch:
        patch.setattr(TokenRepository, "get_by_selector", synchronize_first_reads)
        responses = await gather(*(api_client.post("/api/v1/auth/refresh") for _ in range(2)))
    success, rejected = sorted(responses, key=lambda response: response.status_code)
    assert success.status_code == 200
    assert rejected.status_code == 401
    assert rejected.json()["error"] == "invalid_session"

    api_client.cookies.clear()
    api_client.cookies.set("refresh_token", success.cookies["refresh_token"])
    assert (await api_client.post("/api/v1/auth/refresh")).status_code == 401


async def test_refresh_issue_failure_rolls_back_rotation(
    api_client, account_factory, login_account, session_factory, monkeypatch
):
    logged_in = await login_account(await account_factory())
    original = TokenRepository.insert
    inserted_selector = None

    async def fail_after_insert(self, *args, **kwargs):
        nonlocal inserted_selector
        inserted = await original(self, *args, **kwargs)
        assert inserted is not None
        inserted_selector = inserted.selector
        return None

    with monkeypatch.context() as patch:
        patch.setattr(TokenRepository, "insert", fail_after_insert)
        failed = await api_client.post("/api/v1/auth/refresh")
    assert failed.status_code == 409
    assert failed.json()["error"] == "token_creation_failed"
    assert not failed.headers.get_list("set-cookie")
    assert api_client.cookies["refresh_token"] == logged_in.cookies["refresh_token"]
    assert (await api_client.post("/api/v1/auth/refresh")).status_code == 200

    assert inserted_selector is not None
    async with session_factory() as session:
        assert await TokenRepository(session).get_by_selector(inserted_selector) is None


@pytest.mark.parametrize("state", ["missing", "malformed", "unknown", "revoked", "expired"])
async def test_refresh_rejects_unusable_token(api_client, account_factory, login_account, expire_token, state):
    if state in {"expired", "revoked"}:
        logged_in = await login_account(await account_factory())
        await expire_token(logged_in.cookies["refresh_token"], revoked=state == "revoked")
    elif state != "missing":
        api_client.cookies.set("refresh_token", "invalid" if state == "malformed" else "unknown.selector")
    response = await api_client.post("/api/v1/auth/refresh")
    assert response.status_code == 401
    assert response.json()["error"] == "invalid_session"
    assert not response.headers.get_list("set-cookie")


@pytest.mark.parametrize("values", [{"active": False}, {"email_confirmed": False}], ids=["disabled", "unverified"])
async def test_refresh_checks_current_account_state(api_client, account_factory, login_account, account_state, values):
    account = await account_factory()
    await login_account(account)
    await account_state(account, **values)
    response = await api_client.post("/api/v1/auth/refresh")
    assert response.status_code == 403
    assert not response.headers.get_list("set-cookie")


@pytest.mark.parametrize("stale_cookie", [False, True], ids=["current", "rotated"])
async def test_logout_clears_cookies_and_revokes_refresh(api_client, account_factory, login_account, stale_cookie):
    logged_in = await login_account(await account_factory())
    session = logged_in
    if stale_cookie:
        session = await api_client.post("/api/v1/auth/refresh")
        assert session.status_code == 200
        api_client.cookies.delete("refresh_token")
        api_client.cookies.set("refresh_token", logged_in.cookies["refresh_token"], domain=api_client.base_url.host)

    response = await api_client.post("/api/v1/auth/logout")
    assert response.status_code == 204
    assert response.content == b""
    assert not api_client.cookies.get("access_token")
    assert not api_client.cookies.get("refresh_token")
    assert (await api_client.get("/api/v1/users/me")).status_code == 401
    api_client.cookies.set("access_token", session.cookies["access_token"])
    assert (await api_client.get("/api/v1/users/me")).status_code == 200
    api_client.cookies.set("refresh_token", session.cookies["refresh_token"])
    assert (await api_client.post("/api/v1/auth/refresh")).status_code == 401


async def test_logout_without_session_is_idempotent(api_client):
    assert (await api_client.post("/api/v1/auth/logout")).status_code == 204
    assert (await api_client.post("/api/v1/auth/logout")).status_code == 204


@pytest.mark.parametrize("api_app", [Environment.DEV, Environment.PROD], indirect=True)
@pytest.mark.parametrize("refresh_cookie", [None, "invalid", f"{'a' * 22}.{'b' * 5000}"])
async def test_logout_clears_cookies_for_an_unusable_session(api_client, api_app, refresh_cookie):
    api_client.cookies.set("access_token", "old-access-token")
    if refresh_cookie is not None:
        api_client.cookies.set("refresh_token", refresh_cookie)

    response = await api_client.post("/api/v1/auth/logout")

    assert response.status_code == 204
    cookies = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookies.load(header)
    assert set(cookies) == {"access_token", "refresh_token"}
    secure = api_app.state.settings.app.env == Environment.PROD
    for cookie in cookies.values():
        assert cookie["max-age"] == "0"
        assert cookie["path"] == "/"
        assert cookie["samesite"] == "lax"
        assert cookie["httponly"] is True
        assert bool(cookie["secure"]) is secure


async def test_password_reset_changes_credentials_and_revokes_old_session(
    api_client, account_factory, login_account, email_token
):
    account = await account_factory()
    logged_in = await login_account(account)
    old_refresh = logged_in.cookies["refresh_token"]
    assert (await api_client.post("/api/v1/auth/reset-password", json={"email": account.email})).status_code == 200
    token = email_token(account.email, "Reset your password")
    body = {"token": token, "new_password": "reset-password-new", "confirm_password": "reset-password-new"}
    reset = await api_client.post("/api/v1/auth/reset-password/confirm", json=body)
    assert reset.status_code == 200
    assert reset.json() == {"message": "Password reset successfully. You can now sign in with your new password."}
    assert not reset.headers.get_list("set-cookie")
    api_client.cookies.clear()
    api_client.cookies.set("refresh_token", old_refresh)
    assert (await api_client.post("/api/v1/auth/refresh")).status_code == 401
    api_client.cookies.clear()
    assert (
        await api_client.post("/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD})
    ).status_code == 401
    accepted = await api_client.post(
        "/api/v1/auth/login", json={"login": account.email, "password": body["new_password"]}
    )
    assert accepted.status_code == 200
    assert (await api_client.get("/api/v1/users/me")).status_code == 200
    reused = await api_client.post("/api/v1/auth/reset-password/confirm", json=body)
    assert reused.status_code == 400
    assert reused.json()["error"] == "challenge_already_consumed"


@pytest.mark.parametrize("token", [None, "", "invalid-link", f"{'a' * 22}.{'b' * 73}"])
async def test_password_reset_requires_a_well_formed_token(api_client, token):
    body = {"new_password": "new-password", "confirm_password": "new-password"}
    if token is not None:
        body["token"] = token
    response = await api_client.post("/api/v1/auth/reset-password/confirm", json=body)
    assert response.status_code == 422
    error = response.json()
    assert error["error"] == "validation_error"
    assert error["message"] == "Check the submitted values."
    assert len(error["details"]) == 1
    detail = error["details"][0]
    assert detail["field"] == "token"
    assert detail["message"]
    assert set(detail) == {"field", "message"}


@pytest.mark.parametrize(
    ("token", "status", "error", "message"),
    [
        ("invalid", 400, "token_format_invalid", "Token must contain exactly one '.' separator"),
        (f"unknown-selector.{'b' * 43}", 404, "challenge_not_found", "Challenge not found"),
        (f"{'a' * 22}.{'b' * 73}", 400, "invalid_challenge_token", "Invalid challenge token"),
    ],
)
async def test_malformed_challenges_are_rejected_before_lookup(api_client, mocker, token, status, error, message):
    lookup = mocker.patch.object(ChallengeRepository, "get_by_selector")
    responses = [
        await api_client.get("/api/v1/auth/confirm-email", params={"token": token}),
        await api_client.post("/api/v1/auth/mfa/verify", json={"challenge_token": token, "code": "123456"}),
    ]

    lookup.assert_not_awaited()
    for response in responses:
        assert response.status_code == status
        assert response.json() == {"error": error, "message": message}


async def test_password_reset_rejects_an_unknown_token(api_client):
    response = await api_client.post(
        "/api/v1/auth/reset-password/confirm",
        json={"token": f"{'a' * 22}.{'b' * 43}", "new_password": "new-password", "confirm_password": "new-password"},
    )
    assert response.status_code == 404
    assert response.json()["error"] == "challenge_not_found"


@pytest.mark.parametrize(
    "smtp_error",
    [
        pytest.param(None, id="delivered"),
        pytest.param(SMTPConnectError, id="smtp-down"),
        pytest.param(OSError, id="io-error"),
    ],
)
async def test_password_reset_unknown_email_has_same_public_response(
    api_client, account_factory, mailbox, session_factory, email_token, smtp_error
):
    account = await account_factory()
    mailbox.messages.clear()
    if smtp_error is not None:
        mailbox.error = smtp_error("Simulated SMTP outage")

    path = "/api/v1/auth/reset-password"
    known = await api_client.post(path, json={"email": account.email})
    unknown = await api_client.post(path, json={"email": "unknown@example.com"})

    assert known.status_code == unknown.status_code == 200
    assert known.content == unknown.content

    async with session_factory() as session:
        selector = await session.scalar(
            select(Challenge.selector).where(
                Challenge.user_id == account.id, Challenge.challenge_type == ChallengeType.PASSWORD_RESET
            )
        )
    if smtp_error is None:
        assert len(mailbox.messages) == 1
        assert email_token(account.email, "Reset your password").partition(".")[0] == selector
        return

    assert mailbox.messages == []
    assert selector is None

    mailbox.error = None
    retry = await api_client.post(path, json={"email": account.email})
    assert retry.status_code == known.status_code
    assert retry.content == known.content
    assert len(mailbox.messages) == 1
    token = email_token(account.email, "Reset your password")
    confirmed = await api_client.post(
        f"{path}/confirm",
        json={"token": token, "new_password": "new-reset-password", "confirm_password": "new-reset-password"},
    )
    assert confirmed.status_code == 200


@pytest.mark.parametrize("operation", ["change", "reset"])
async def test_password_update_consumes_pending_challenges(
    api_client, mfa_account, account_factory, email_token, totp_clock, operation
):
    account, secret = mfa_account
    other = await account_factory()

    async def request_reset(user):
        response = await api_client.post("/api/v1/auth/reset-password", json={"email": user.email})
        assert response.status_code == 200, response.text
        return email_token(user.email, "Reset your password")

    new_password = "replacement-password"

    async def confirm_reset(token):
        return await api_client.post(
            "/api/v1/auth/reset-password/confirm",
            json={"token": token, "new_password": new_password, "confirm_password": new_password},
        )

    old_reset_token = await request_reset(account)
    other_reset_token = await request_reset(other)
    pending_login = await api_client.post(
        "/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD}
    )
    pending_refresh = await api_client.post("/api/v1/auth/refresh")
    pending_disable = await api_client.post("/api/v1/auth/mfa/disable")
    assert pending_login.status_code == pending_refresh.status_code == pending_disable.status_code == 200

    if operation == "change":
        updated = await api_client.post(
            "/api/v1/users/me/password", json={"old_password": DEFAULT_TEST_PASSWORD, "new_password": new_password}
        )
    else:
        updated = await confirm_reset(await request_reset(account))
    assert updated.status_code == 200, updated.text

    rejected_reset = await confirm_reset(old_reset_token)
    assert rejected_reset.status_code == 400
    assert rejected_reset.json()["error"] == "challenge_already_consumed"
    for pending in (pending_login, pending_refresh, pending_disable):
        rejected = await api_client.post(
            "/api/v1/auth/mfa/verify",
            json={"challenge_token": pending.json()["challenge_token"], "code": totp_clock.code(secret)},
        )
        assert rejected.status_code == 400
        assert rejected.json()["error"] == "challenge_already_consumed"

    assert (await confirm_reset(other_reset_token)).status_code == 200


@pytest.mark.parametrize("case", ["mismatch", "expired"])
async def test_reset_rejection_preserves_old_credentials(api_client, account_factory, email_token, expire_token, case):
    account = await account_factory()
    assert (await api_client.post("/api/v1/auth/reset-password", json={"email": account.email})).status_code == 200
    token = email_token(account.email, "Reset your password")
    if case == "expired":
        await expire_token(token, challenge=True)
    body = {
        "token": token,
        "new_password": "new-password",
        "confirm_password": "different" if case == "mismatch" else "new-password",
    }
    response = await api_client.post("/api/v1/auth/reset-password/confirm", json=body)
    assert response.status_code == (422 if case == "mismatch" else 400)
    assert (
        await api_client.post("/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD})
    ).status_code == 200
    if case == "mismatch":
        error = response.json()
        assert error["error"] == "validation_error"
        assert error["details"] == [{"message": "Value error, Passwords don't match"}]
        assert all(value not in response.text for value in body.values())
        body["confirm_password"] = body["new_password"]
        assert (await api_client.post("/api/v1/auth/reset-password/confirm", json=body)).status_code == 200
    else:
        assert response.json()["error"] == "challenge_expired"


async def test_email_verification_token_cannot_reset_password(api_client, email_token, registration_payload):
    assert (await api_client.post(REGISTER_URL, json=registration_payload)).status_code == 202
    token = email_token(registration_payload["email"], "Verify your email address")
    response = await api_client.post(
        "/api/v1/auth/reset-password/confirm",
        json={"token": token, "new_password": "new-password", "confirm_password": "new-password"},
    )
    assert response.status_code == 400
    assert (await api_client.get("/api/v1/auth/confirm-email", params={"token": token})).status_code == 201
    assert (await api_client.post("/api/v1/auth/login", json=credentials(registration_payload))).status_code == 200


async def test_password_reset_token_cannot_confirm_email(api_client, account_factory, email_token):
    account = await account_factory(email_confirmed=False)
    assert (await api_client.post("/api/v1/auth/reset-password", json={"email": account.email})).status_code == 200
    token = email_token(account.email, "Reset your password")
    assert (await api_client.get("/api/v1/auth/confirm-email", params={"token": token})).status_code == 400
    assert (
        await api_client.post("/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD})
    ).status_code == 403


@pytest.mark.parametrize(
    "challenge_type", [ChallengeType.LOGIN, ChallengeType.REFRESH, ChallengeType.MFA_ENABLE, ChallengeType.MFA_DISABLE]
)
async def test_email_operations_reject_mfa_challenges(api_client, account_factory, issue_challenge, challenge_type):
    account = await account_factory(email_confirmed=False)
    token = await issue_challenge(account, challenge_type)

    confirm = await api_client.get("/api/v1/auth/confirm-email", params={"token": token})
    reset = await api_client.post(
        "/api/v1/auth/reset-password/confirm",
        json={"token": token, "new_password": "new-password", "confirm_password": "new-password"},
    )

    for response in (confirm, reset):
        assert response.status_code == 400
        assert response.json()["error"] == "unsupported_challenge_type"


@pytest.mark.parametrize("subject", ["Verify your email address", "Reset your password"])
async def test_mfa_verify_rejects_challenge_type_before_checking_code(
    api_client, registration_payload, email_token, subject
):
    assert (await api_client.post(REGISTER_URL, json=registration_payload)).status_code == 202
    email = registration_payload["email"]
    if subject == "Reset your password":
        requested = await api_client.post("/api/v1/auth/reset-password", json={"email": email})
        assert requested.status_code == 200

    response = await api_client.post(
        "/api/v1/auth/mfa/verify", json={"challenge_token": email_token(email, subject), "code": "000000"}
    )

    assert response.status_code == 400
    assert response.json()["error"] == "unsupported_challenge_type"


@pytest.mark.parametrize("action", ["enable", "disable"])
async def test_mfa_management_requires_session(api_client, action):
    assert (await api_client.post(f"/api/v1/auth/mfa/{action}")).status_code == 401


async def test_mfa_setup_requires_correct_code(api_client, account_factory, login_account, totp_clock):
    account = await account_factory()
    await login_account(account)
    setup = await api_client.post("/api/v1/auth/mfa/enable")
    assert setup.status_code == 200
    data = setup.json()
    secret = parse_qs(urlsplit(data["uri"]).query)["secret"][0]
    rejected = await api_client.post(
        "/api/v1/auth/mfa/verify", json={"challenge_token": data["challenge_token"], "code": "invalid"}
    )
    assert rejected.status_code == 400
    accepted = await api_client.post(
        "/api/v1/auth/mfa/verify", json={"challenge_token": data["challenge_token"], "code": totp_clock.code(secret)}
    )
    assert accepted.status_code == 200
    assert (await api_client.post("/api/v1/auth/mfa/enable")).status_code == 400
    replay = await api_client.post(
        "/api/v1/auth/mfa/verify", json={"challenge_token": data["challenge_token"], "code": totp_clock.code(secret)}
    )
    assert replay.status_code == 400
    api_client.cookies.clear()
    login = await api_client.post(
        "/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD}
    )
    assert "challenge_token" in login.json()
    assert not login.headers.get_list("set-cookie")


@pytest.mark.parametrize("api_app", [Environment.DEV, Environment.PROD], indirect=True)
async def test_mfa_login_completes_with_session(api_client, api_app, mfa_account, totp_clock):
    secure = api_app.state.settings.app.env == Environment.PROD
    account, secret = mfa_account
    api_client.cookies.clear()
    started = await api_client.post(
        "/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD}
    )
    assert started.status_code == 200
    assert not started.headers.get_list("set-cookie")
    token = started.json()["challenge_token"]
    verified = await api_client.post(
        "/api/v1/auth/mfa/verify", json={"challenge_token": token, "code": totp_clock.code(secret)}
    )
    assert verified.status_code == 200
    assert verified.cookies.get("access_token")
    assert verified.cookies.get("refresh_token")
    assert {cookie.name: cookie.secure for cookie in verified.cookies.jar} == {
        "access_token": secure,
        "refresh_token": secure,
    }
    assert (await api_client.get("/api/v1/users/me")).status_code == 200


@pytest.mark.usefixtures("concurrent_session_factory")
async def test_mfa_login_challenge_completes_only_once(api_client, mfa_account, totp_clock):
    account, secret = mfa_account
    api_client.cookies.clear()
    started = await api_client.post(
        "/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD}
    )
    assert started.status_code == 200
    body = {"challenge_token": started.json()["challenge_token"], "code": totp_clock.code(secret)}

    responses = await gather(*(api_client.post("/api/v1/auth/mfa/verify", json=body) for _ in range(2)))

    successful = [response for response in responses if response.status_code == 200]
    assert len(successful) == 1
    assert successful[0].cookies.get("refresh_token")
    rejected = next(response for response in responses if response.status_code != 200)
    assert (rejected.status_code, rejected.json()["error"]) in {
        (400, "challenge_already_consumed"),
        (400, "invalid_mfa_code"),
    }
    assert not rejected.headers.get_list("set-cookie")
    replay = await api_client.post("/api/v1/auth/mfa/verify", json=body)
    assert replay.status_code == 400
    assert replay.json()["error"] == "challenge_already_consumed"


@pytest.mark.usefixtures("concurrent_session_factory")
async def test_same_totp_step_only_completes_one_of_two_challenges(
    api_client, mfa_account, issue_challenge, totp_clock, monkeypatch
):
    account, secret = mfa_account
    api_client.cookies.clear()
    await api_client.get("/api/v1/auth/csrf")
    first = await issue_challenge(account, ChallengeType.LOGIN)
    second = await issue_challenge(account, ChallengeType.LOGIN)
    assert first != second
    code = totp_clock.code(secret)
    bodies = [{"challenge_token": token, "code": code} for token in (first, second)]

    barrier = Barrier(2)
    accept_step = UserMFARepository.accept_totp_step

    async def accept_concurrently(repository, factor_id, step):
        await wait_for(barrier.wait(), timeout=3)
        return await accept_step(repository, factor_id, step)

    path = "/api/v1/auth/mfa/verify"
    with monkeypatch.context() as patch:
        patch.setattr(UserMFARepository, "accept_totp_step", accept_concurrently)
        responses = await gather(*(api_client.post(path, json=body) for body in bodies))

    assert sorted(reply.status_code for reply in responses) == [200, 400]
    successful = next(reply for reply in responses if reply.status_code == 200)
    assert successful.cookies.get("refresh_token")
    rejected = next(reply for reply in responses if reply.status_code == 400)
    assert rejected.json()["error"] == "invalid_mfa_code"
    assert not rejected.headers.get_list("set-cookie")

    pending = bodies[responses.index(rejected)]
    totp_clock.advance()
    old_code = await api_client.post(path, json=pending)
    assert old_code.status_code == 400
    assert old_code.json()["error"] == "invalid_mfa_code"
    accepted = await api_client.post(path, json={**pending, "code": totp_clock.code(secret)})
    assert accepted.status_code == 200
    assert accepted.cookies.get("refresh_token")


async def test_totp_step_can_be_retried_after_transaction_rollback(
    api_client, mfa_account, issue_challenge, totp_clock, mocker
):
    account, secret = mfa_account
    api_client.cookies.clear()
    token = await issue_challenge(account, ChallengeType.LOGIN)
    body = {"challenge_token": token, "code": totp_clock.code(secret)}
    path = "/api/v1/auth/mfa/verify"

    commit = mocker.patch.object(AsyncSession, "commit", side_effect=RuntimeError("Simulated commit failure"))
    failed = await api_client.post(path, json=body)
    assert failed.status_code == 500
    assert not failed.headers.get_list("set-cookie")
    commit.assert_awaited_once()
    mocker.stop(commit)

    retry = await api_client.post(path, json=body)
    assert retry.status_code == 200
    assert retry.cookies.get("refresh_token")


async def test_mfa_login_challenge_rejects_a_newly_blocked_account(api_client, mfa_account, account_state, totp_clock):
    account, secret = mfa_account
    api_client.cookies.clear()
    started = await api_client.post(
        "/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD}
    )
    assert started.status_code == 200

    await account_state(account, active=False)
    response = await api_client.post(
        "/api/v1/auth/mfa/verify",
        json={"challenge_token": started.json()["challenge_token"], "code": totp_clock.code(secret)},
    )

    assert response.status_code == 403
    assert response.json()["error"] == "account_disabled"
    assert not response.headers.get_list("set-cookie")


async def test_mfa_refresh_requires_verification_before_issuing_session(api_client, mfa_account, totp_clock):
    account, secret = mfa_account
    original_refresh = api_client.cookies["refresh_token"]
    response = await api_client.post("/api/v1/auth/refresh")
    assert response.status_code == 200
    challenge_token = response.json()["challenge_token"]
    assert not response.headers.get_list("set-cookie")

    rejected = await api_client.post(
        "/api/v1/auth/mfa/verify", json={"challenge_token": challenge_token, "code": "invalid"}
    )
    assert rejected.status_code == 400
    assert not rejected.headers.get_list("set-cookie")
    assert api_client.cookies["refresh_token"] == original_refresh

    pending = await api_client.post("/api/v1/auth/refresh")
    assert pending.status_code == 200

    login = await api_client.post(
        "/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD}
    )
    assert login.status_code == 200
    other_session = await api_client.post(
        "/api/v1/auth/mfa/verify",
        json={"challenge_token": login.json()["challenge_token"], "code": totp_clock.code(secret)},
    )
    assert other_session.status_code == 200
    other_refresh = other_session.cookies["refresh_token"]

    totp_clock.advance()
    verified = await api_client.post(
        "/api/v1/auth/mfa/verify",
        json={"challenge_token": challenge_token, "code": totp_clock.code(secret)},
    )
    assert verified.status_code == 200
    assert verified.cookies.get("access_token")
    new_refresh = verified.cookies["refresh_token"]
    assert new_refresh != original_refresh

    totp_clock.advance()
    still_pending = await api_client.post(
        "/api/v1/auth/mfa/verify",
        json={"challenge_token": pending.json()["challenge_token"], "code": totp_clock.code(secret)},
    )
    assert still_pending.status_code == 401
    assert not still_pending.headers.get_list("set-cookie")

    assert "challenge_token" in (await api_client.post("/api/v1/auth/refresh")).json()
    api_client.cookies.clear()
    api_client.cookies.set("refresh_token", original_refresh)
    assert (await api_client.post("/api/v1/auth/refresh")).status_code == 401

    api_client.cookies.clear()
    api_client.cookies.set("refresh_token", other_refresh)
    assert "challenge_token" in (await api_client.post("/api/v1/auth/refresh")).json()


@pytest.mark.parametrize("operation", ["logout", "reuse"])
async def test_pending_mfa_refresh_cannot_restore_revoked_family(api_client, mfa_account, totp_clock, operation):
    _, secret = mfa_account
    original = api_client.cookies["refresh_token"]

    async def challenge():
        response = await api_client.post("/api/v1/auth/refresh")
        assert response.status_code == 200
        return response.json()["challenge_token"]

    async def verify(token):
        return await api_client.post(
            "/api/v1/auth/mfa/verify",
            json={"challenge_token": token, "code": totp_clock.code(secret)},
        )

    if operation == "reuse":
        assert (await verify(await challenge())).status_code == 200
        totp_clock.advance()
    pending = await challenge()

    if operation == "logout":
        assert (await api_client.post("/api/v1/auth/logout")).status_code == 204
    else:
        api_client.cookies.clear()
        api_client.cookies.set("refresh_token", original)
        assert (await api_client.post("/api/v1/auth/refresh")).status_code == 401

    rejected = await verify(pending)
    assert rejected.status_code == 401
    assert rejected.json()["error"] == "invalid_session"
    assert not rejected.headers.get_list("set-cookie")


async def test_mfa_disable_does_not_disclose_existing_secret(api_client, mfa_account):
    _, secret = mfa_account
    response = await api_client.post("/api/v1/auth/mfa/disable")
    assert response.status_code == 200
    assert "challenge_token" in response.json()
    assert "uri" not in response.json()
    assert secret not in response.text


async def test_mfa_disable_requires_code_and_allows_password_login(api_client, mfa_account, totp_clock):
    account, secret = mfa_account
    requested = await api_client.post("/api/v1/auth/mfa/disable")
    assert requested.status_code == 200
    token = requested.json()["challenge_token"]
    bad = await api_client.post("/api/v1/auth/mfa/verify", json={"challenge_token": token, "code": "invalid"})
    assert bad.status_code == 400
    api_client.cookies.clear()
    still_protected = await api_client.post(
        "/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD}
    )
    assert "challenge_token" in still_protected.json()
    good = await api_client.post(
        "/api/v1/auth/mfa/verify", json={"challenge_token": token, "code": totp_clock.code(secret)}
    )
    assert good.status_code == 200
    logged_in = await api_client.post(
        "/api/v1/auth/login", json={"login": account.email, "password": DEFAULT_TEST_PASSWORD}
    )
    assert logged_in.cookies.get("access_token")
    assert (await api_client.get("/api/v1/users/me")).status_code == 200


@pytest.mark.parametrize("factor_state", ["replaced", "unconfirmed"])
async def test_mfa_disable_requires_the_original_enabled_factor(
    api_client, mfa_account, mfa_factor_state, totp_clock, factor_state
):
    account, secret = mfa_account
    requested = await api_client.post("/api/v1/auth/mfa/disable")
    assert requested.status_code == 200
    if factor_state == "replaced":
        await mfa_factor_state(account, id=uuid4())
    else:
        await mfa_factor_state(account, enabled=False)

    response = await api_client.post(
        "/api/v1/auth/mfa/verify",
        json={"challenge_token": requested.json()["challenge_token"], "code": totp_clock.code(secret)},
    )

    assert response.status_code == 400
    assert response.json()["error"] == "invalid_mfa_code"


async def test_mfa_disable_rejects_a_legacy_unbound_challenge(api_client, mfa_account, issue_challenge, totp_clock):
    account, secret = mfa_account
    token = await issue_challenge(account, ChallengeType.MFA_DISABLE)

    response = await api_client.post(
        "/api/v1/auth/mfa/verify", json={"challenge_token": token, "code": totp_clock.code(secret)}
    )

    assert response.status_code == 400
    assert response.json()["error"] == "invalid_challenge_token"
