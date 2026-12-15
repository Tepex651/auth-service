import importlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from secrets import token_urlsafe
from time import time_ns
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import jwt
import pyotp
import pytest
import pytest_asyncio
from cryptography.fernet import Fernet
from httpx import ASGITransport
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker
from tests.browser_client import BrowserClient
from tests.database import delete_test_users, local_database_settings
from tests.settings import DEFAULT_TEST_PASSWORD, load_test_settings

from app.api.dependencies.service import get_challenge_service, get_email_notification, get_user_service
from app.api.v1.schemas.requests.user import CreateUserRequest
from app.clients.smtp_client import SMTPClient
from app.constants import Roles
from app.containers.enums import Environment, LogLevel
from app.containers.user import LocalUserRegistration
from app.db import session as db
from app.db.models.challenge import Challenge
from app.db.models.permission import Permission
from app.db.models.role import Role
from app.db.models.token import Token
from app.db.models.user import User
from app.db.models.user_mfa import UserMFA
from app.notification.email_notification import EmailNotification
from app.settings import (
    AppSettings,
    AuthRateLimitSettings,
    RedisSettings,
    Settings,
    SMTP_Settings,
    TokenSettings,
)


@dataclass
class TotpClock:
    now: datetime

    def code(self, secret: str) -> str:
        return pyotp.TOTP(secret).at(self.now)

    def advance(self) -> None:
        self.now += timedelta(seconds=30)


@pytest.fixture
def totp_clock(mocker):
    clock = TotpClock(datetime(2026, 1, 1, tzinfo=UTC))
    mocker.patch("app.service.mfa.methods.datetime").now.side_effect = lambda _: clock.now
    return clock


@dataclass
class RecordingSMTPClient(SMTPClient):
    messages: list[EmailMessage] = field(default_factory=list)
    error: Exception | None = None

    async def send(self, message: EmailMessage) -> None:
        if self.error is not None:
            raise self.error
        self.messages.append(message)


@pytest.fixture(scope="session")
def test_settings():
    return load_test_settings(
        Settings,
        app=load_test_settings(
            AppSettings,
            env=Environment.TEST,
            app_host="127.0.0.1",
            app_port="8000",
            browser_origins=["https://auth.localhost", "https://trusted.localhost"],
            encryption_current_key=Fernet.generate_key().decode(),
            bcrypt_cost=4,
            log_level=LogLevel.WARNING,
        ),
        db=local_database_settings(),
        token=load_test_settings(TokenSettings, secret_key=token_urlsafe(32)),
        smtp=load_test_settings(SMTP_Settings, token="test-only", host="localhost", port=1025, web_port=8025),
        redis=RedisSettings.model_validate({}),
        auth_rate_limit=load_test_settings(AuthRateLimitSettings, login_ip_email_attempts=100),
    )


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def api_app(test_settings, request):
    environment = getattr(request, "param", test_settings.app.env)
    settings = test_settings.model_copy(update={"app": test_settings.app.model_copy(update={"env": environment})})
    # Let init_db create a fresh application pool for these settings.
    with patch.object(db, "engine", None), patch.object(db, "async_session_factory", None):
        with patch("app.settings.get_settings", return_value=settings):
            main = importlib.import_module("app.main")
        app = main.create_app(settings) if db.engine is None else main.app
        engine = db.engine
        assert engine is not None
        try:
            async with app.router.lifespan_context(app):
                yield app
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()


@pytest.fixture
def created_account_ids() -> set[UUID]:
    return set()


@pytest_asyncio.fixture(loop_scope="session")
async def rollback_session_factory(api_app, monkeypatch):
    engine = db.engine
    assert engine is not None

    async with engine.connect() as connection:
        transaction = await connection.begin()
        factory = async_sessionmaker(
            connection, expire_on_commit=False, autoflush=False, join_transaction_mode="create_savepoint"
        )

        async def get_test_db_session():
            async with db.session_transaction(factory) as session:
                yield session

        try:
            with monkeypatch.context() as overrides:
                overrides.setitem(api_app.dependency_overrides, db.get_db_session, get_test_db_session)
                yield factory
        finally:
            await transaction.rollback()


@pytest_asyncio.fixture(loop_scope="session")
async def concurrent_session_factory(api_app, created_account_ids):
    factory = db.get_session_factory()
    try:
        yield factory
    finally:
        if created_account_ids:
            async with factory.begin() as session:
                await delete_test_users(session, created_account_ids)


@pytest.fixture(autouse=True)
def session_factory(request):
    if "concurrent_session_factory" in request.fixturenames:
        return request.getfixturevalue("concurrent_session_factory")
    return request.getfixturevalue("rollback_session_factory")


@pytest.fixture
def user_payload_factory():
    def make_payload(**overrides):
        name = f"it-{time_ns()}-{uuid4().hex[:6]}"
        payload = {"username": name, "email": f"{name}@example.com", "password": DEFAULT_TEST_PASSWORD}
        payload.update(overrides)
        return payload

    return make_payload


@pytest.fixture
def registration_payload(user_payload_factory):
    return user_payload_factory()


@pytest.fixture
def mailbox():
    return RecordingSMTPClient()


@pytest_asyncio.fixture(scope="function", loop_scope="session")
async def api_client(api_app, session_factory, mailbox):
    original = api_app.dependency_overrides.copy()
    api_app.dependency_overrides[get_email_notification] = lambda: EmailNotification(
        email_client=mailbox, public_base_url=api_app.state.settings.app.public_base_url
    )
    try:
        async with BrowserClient(
            transport=ASGITransport(app=api_app, raise_app_exceptions=False), base_url="https://auth.localhost"
        ) as client:
            yield client
    finally:
        api_app.dependency_overrides.clear()
        api_app.dependency_overrides.update(original)


@pytest.fixture
def email_token(mailbox):
    def read_token(email, subject):
        message = next(
            message
            for message in reversed(mailbox.messages)
            if str(message["To"]) == email and message["Subject"] == subject
        )
        return parse_qs(urlsplit(message.get_content().strip().split()[-1]).query)["token"][0]

    return read_token


@pytest.fixture
def account_state(session_factory):
    async def change(account, *, role=None, **values):
        # Fixture-only arrangement for states without a public API (for example
        # unconfirmed email). Assertions in test bodies always use HTTP.
        async with session_factory() as session:
            if role is not None:
                values["role_id"] = (await session.scalars(select(Role.id).where(Role.name == role))).one()
            await session.execute(update(User).where(User.id == account.id).values(**values))
            await session.commit()

    return change


@pytest.fixture
def mfa_factor_state(session_factory):
    async def change(account, **values):
        async with session_factory.begin() as session:
            await session.execute(update(UserMFA).where(UserMFA.user_id == account.id).values(**values))

    return change


@pytest.fixture
def issue_challenge(api_app, session_factory):
    async def issue(account, challenge_type, *, payload=None):
        async with session_factory.begin() as session:
            service = get_challenge_service(api_app.state.settings, session, api_app.state.hasher)
            return await service.start_challenge(challenge_type, account.id, payload=payload)

    return issue


@pytest.fixture
def account_factory(api_app, user_payload_factory, session_factory, created_account_ids):
    async def create_account(*, role="user", active=True, email_confirmed=True) -> User:
        payload = CreateUserRequest.model_validate(user_payload_factory())
        async with session_factory.begin() as session:
            user_service = get_user_service(session, api_app.state.hasher)
            user = await user_service.create_user(
                LocalUserRegistration(payload.username, payload.email, payload.password, role=Roles(role))
            )
            created_account_ids.add(user.id)
            if email_confirmed:
                await user_service.confirm_email(user.id, email_confirmed=True)
            if not active:
                await user_service.set_active(user.id, active=False)
            await session.refresh(user, attribute_names=["role", "active", "email_confirmed"])
        return user

    return create_account


@pytest.fixture
def access_token_factory(test_settings):
    def create_access_token(account, *, is_admin=False, ttl=timedelta(minutes=5), signing_key=None, **claims):
        now = datetime.now(UTC)
        payload = {
            "sub": str(account.id),
            "is_admin": is_admin,
            "iat": int(now.timestamp()),
            "exp": int((now + ttl).timestamp()),
            "aud": "iam",
            "iss": "iam",
        }
        payload.update(claims)
        if payload["sub"] is None:
            del payload["sub"]
        return jwt.encode(
            payload, signing_key or test_settings.token.secret_key, algorithm=test_settings.token.jwt_algorithm
        )

    return create_access_token


@pytest.fixture
def login_account(api_client):
    async def login(account):
        response = await api_client.post(
            "/api/v1/auth/login", json={"email": account.email, "password": DEFAULT_TEST_PASSWORD}
        )
        assert response.status_code == 200, response.text
        assert response.cookies.get("access_token")
        assert response.cookies.get("refresh_token")
        return response

    return login


@pytest.fixture
def expire_token(session_factory):
    async def expire(raw_token, *, challenge=False, revoked=False):
        model = Challenge if challenge else Token
        values = {"revoked": True} if revoked else {"expires_at": datetime.now(UTC) - timedelta(minutes=1)}
        async with session_factory() as session:
            await session.execute(update(model).where(model.selector == raw_token.split(".")[0]).values(**values))
            await session.commit()

    return expire


@pytest.fixture
def delete_account(session_factory):
    async def remove(account):
        async with session_factory.begin() as session:
            await delete_test_users(session, [account.id])

    return remove


@pytest.fixture
def permission_factory(session_factory):
    async def create_permissions():
        suffix = uuid4().hex
        permissions = (
            Permission(resource="users", action=f"read-{suffix}", description="Read users"),
            Permission(resource="users", action=f"write-{suffix}"),
        )
        async with session_factory.begin() as session:
            session.add_all(permissions)
            await session.flush()
            count = await session.scalar(select(func.count()).select_from(Permission))
            offsets = [
                await session.scalar(select(func.count()).select_from(Permission).where(Permission.action < p.action))
                for p in permissions
            ]
        return count, list(zip(permissions, offsets, strict=True))

    return create_permissions


@pytest_asyncio.fixture(scope="function", loop_scope="session")
async def mfa_account(account_factory, login_account, api_client, totp_clock):
    account = await account_factory()
    await login_account(account)
    setup = await api_client.post("/api/v1/auth/mfa/enable")
    assert setup.status_code == 200, setup.text
    secret = parse_qs(urlsplit(setup.json()["uri"]).query)["secret"][0]
    confirmed = await api_client.post(
        "/api/v1/auth/mfa/verify",
        json={"challenge_token": setup.json()["challenge_token"], "code": totp_clock.code(secret)},
    )
    assert confirmed.status_code == 200, confirmed.text
    totp_clock.advance()
    return account, secret
