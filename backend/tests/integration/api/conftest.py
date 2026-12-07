import importlib
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from secrets import token_urlsafe
from time import time_ns
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import jwt
import pyotp
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from httpx import ASGITransport
from sqlalchemy import create_engine, delete, select, update
from sqlalchemy.engine import make_url

from app.api.dependencies.service import get_challenge_service, get_email_notification
from app.clients.smtp_client import SMTPClient
from app.containers.enums import Environment, LogLevel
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
    DB_Settings,
    RedisSettings,
    Settings,
    SMTP_Settings,
    TokenSettings,
)
from tests.browser_client import BrowserClient
from tests.settings import load_test_settings


@dataclass(frozen=True)
class Account:
    id: UUID
    email: str
    username: str
    password: str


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
class TestData:
    emails: set[str] = field(default_factory=set)
    permission_ids: set[int] = field(default_factory=set)


@dataclass
class RecordingSMTPClient(SMTPClient):
    messages: list[EmailMessage] = field(default_factory=list)
    error: Exception | None = None

    async def send(self, message: EmailMessage) -> None:
        if self.error is not None:
            raise self.error
        self.messages.append(message)


@pytest.fixture(scope="session")
def migrated_database():
    raw_url = os.environ.get("TEST_DATABASE_URL")
    if not raw_url:
        pytest.skip("Set TEST_DATABASE_URL; see tests/integration/api/README.md")
    maintenance_url = make_url(raw_url)
    if maintenance_url.get_backend_name() != "postgresql" or not (maintenance_url.database or "").endswith("_test"):
        pytest.fail("TEST_DATABASE_URL must point to a PostgreSQL maintenance database ending in _test")

    # The supplied DB is only used to CREATE/DROP our own uniquely named DB.
    name = f"auth_api_{time_ns()}_{uuid4().hex[:8]}_test"
    url = maintenance_url.set(database=name)
    admin_engine = create_engine(maintenance_url.set(drivername="postgresql+psycopg2"), isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as connection:
        connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
    try:
        backend_dir = Path(__file__).resolve().parents[3]
        config = Config(str(backend_dir / "alembic.ini"))
        config.set_main_option("script_location", str(backend_dir / "alembic"))
        with patch.dict(
            os.environ,
            {
                "DB_HOST": url.host or "localhost",
                "DB_PORT": str(url.port or 5432),
                "DB_USER": url.username or "",
                "DB_PASSWORD": url.password or "",
                "DB_NAME": name,
                "PGOPTIONS": "-c search_path=public",
                "BOOTSTRAP_ADMIN_PASSWORD": "test-only-bootstrap-admin-password",
                "BOOTSTRAP_USER_PASSWORD": "test-only-bootstrap-user-password",
            },
        ):
            command.upgrade(config, "head")
        yield url
    finally:
        with admin_engine.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')
        admin_engine.dispose()


@pytest.fixture(scope="session")
def test_settings(migrated_database):
    url = migrated_database
    redis_port = os.environ.get("TEST_REDIS_PORT")
    if not redis_port:
        pytest.skip("Set TEST_REDIS_PORT; see tests/integration/api/README.md")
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
        db=load_test_settings(
            DB_Settings,
            host=url.host or "localhost",
            port=url.port or 5432,
            user=url.username or "",
            password=url.password or "",
            name=url.database,
        ),
        token=load_test_settings(TokenSettings, secret_key=token_urlsafe(32)),
        smtp=load_test_settings(SMTP_Settings, token="test-only", host="localhost", port=1025, web_port=8025),
        redis=load_test_settings(RedisSettings, host="127.0.0.1", port=int(redis_port)),
        auth_rate_limit=load_test_settings(AuthRateLimitSettings, login_ip_email_attempts=100),
    )


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def api_app(test_settings, request):
    environment = getattr(request, "param", test_settings.app.env)
    settings = test_settings.model_copy(update={"app": test_settings.app.model_copy(update={"env": environment})})
    # init_db itself creates the application's pool and session factory using
    # the temporary DB settings. No per-request DB dependency is overridden.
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


@pytest.fixture(scope="session")
def session_factory(api_app):
    return db.get_session_factory()


@pytest_asyncio.fixture(scope="function", loop_scope="session")
async def test_data(session_factory):
    data = TestData()
    try:
        yield data
    finally:
        # No DELETE endpoint exists. Cleanup is infrastructure, not a test
        # assertion, and only removes users/permissions registered by this test.
        async with session_factory() as session:
            ids = list((await session.scalars(select(User.id).where(User.email.in_(data.emails)))).all())
            for model in (Challenge, Token, UserMFA):
                await session.execute(delete(model).where(model.user_id.in_(ids)))
            await session.execute(delete(User).where(User.id.in_(ids)))
            await session.execute(delete(Permission).where(Permission.id.in_(data.permission_ids)))
            await session.commit()


@pytest.fixture
def user_payload_factory(test_data):
    def make_payload(**overrides):
        name = f"it-{time_ns()}-{uuid4().hex[:6]}"
        payload = {"username": name, "email": f"{name}@example.com", "password": "test-account-password"}
        payload.update(overrides)
        email = payload["email"]
        if isinstance(email, str):
            test_data.emails.add(email)
        return payload

    return make_payload


@pytest.fixture
def registration_payload(user_payload_factory):
    return user_payload_factory()


@pytest.fixture
def mailbox():
    return RecordingSMTPClient()


@pytest_asyncio.fixture(scope="function", loop_scope="session")
async def api_client(api_app, test_data, mailbox):
    original = api_app.dependency_overrides.copy()
    api_app.dependency_overrides[get_email_notification] = lambda: EmailNotification(email_client=mailbox)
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
def account_factory(api_client, user_payload_factory, email_token, account_state, session_factory):
    async def create_account(*, role="user", active=True, email_confirmed=True):
        payload = user_payload_factory()
        registered = await api_client.post("/api/v1/auth/register", json=payload)
        assert registered.status_code == 202, registered.text
        if email_confirmed:
            token = email_token(payload["email"], "Verify your email address")
            confirmed = await api_client.get("/api/v1/auth/confirm-email", params={"token": token})
            assert confirmed.status_code == 201, confirmed.text
        # Registration doesn't expose the ID and unconfirmed accounts cannot
        # log in. This lookup belongs only to fixture setup, not assertions.
        async with session_factory() as session:
            user_id = (await session.scalars(select(User.id).where(User.email == payload["email"]))).one()
        account = Account(
            id=user_id, email=payload["email"], username=payload["username"], password=payload["password"]
        )
        if role != "user" or not active:
            await account_state(account, role=role, active=active)
        return account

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
            "/api/v1/auth/login", json={"email": account.email, "password": account.password}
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
        async with session_factory() as session:
            for model in (Challenge, Token, UserMFA):
                await session.execute(delete(model).where(model.user_id == account.id))
            await session.execute(delete(User).where(User.id == account.id))
            await session.commit()

    return remove


@pytest.fixture
def permission_factory(test_data, session_factory):
    async def create_permissions():
        async with session_factory() as session:
            permissions = [
                Permission(resource="users", action="read", description="Read users"),
                Permission(resource="users", action="write"),
            ]
            session.add_all(permissions)
            await session.commit()
            test_data.permission_ids.update(permission.id for permission in permissions)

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
