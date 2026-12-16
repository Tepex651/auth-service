import asyncio
from secrets import token_urlsafe
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from tests.database import delete_test_users

from app.api.dependencies.service import get_identity_service, get_user_service
from app.clients.ldap_connector import LDAPConnector
from app.containers.enums import ProviderProtocol
from app.containers.identity import ExternalPrincipal
from app.containers.provider_config import OIDCConfig
from app.db.models.external_identity import ExternalIdentity
from app.db.models.identity_provider import IdentityProvider
from app.db.models.user import User
from app.repository.external_identity import ExternalIdentityRepository
from app.repository.identity_provider import IdentityProviderRepository
from app.security.password.encryption import Encryption

pytestmark = [pytest.mark.postgres, pytest.mark.asyncio(loop_scope="session")]


@pytest_asyncio.fixture(loop_scope="session")
async def ldap_provider(session_factory, test_settings):
    provider_id = f"it-ldap-{uuid4().hex}"
    secret = token_urlsafe()
    async with session_factory.begin() as session:
        session.add(
            IdentityProvider(
                id=provider_id,
                name="Directory",
                protocol=ProviderProtocol.LDAP,
                enabled=True,
                config={
                    "host": "ldap.example.com",
                    "port": 636,
                    "base_dn": "dc=example,dc=com",
                    "bind_dn": "cn=reader,dc=example,dc=com",
                    "login_attribute": "uid",
                },
                encrypted_secret=Encryption(test_settings.app.encryption_current_key).encrypt(secret),
            )
        )
    try:
        yield provider_id, secret
    finally:
        async with session_factory.begin() as session:
            user_ids = (
                await session.scalars(
                    select(ExternalIdentity.user_id).where(ExternalIdentity.provider_id == provider_id)
                )
            ).all()
            await delete_test_users(session, user_ids)
            await session.execute(delete(IdentityProvider).where(IdentityProvider.id == provider_id))


async def test_ldap_sign_in_provisions_once_and_uses_common_mfa(
    api_client, ldap_provider, session_factory, mailbox, totp_clock, mocker
):
    provider_id, bind_password = ldap_provider
    subject = str(uuid4())
    email = f"it-{uuid4().hex}@example.com"
    credentials = {"provider_id": provider_id, "login": "directory-user", "password": token_urlsafe()}
    connector = mocker.patch.object(
        LDAPConnector, "authenticate", return_value=ExternalPrincipal(subject, email, "directory-user")
    )

    created = await api_client.post("/api/v1/auth/login", json=credentials)
    assert created.status_code == 200, created.text
    config, bind_secret, submitted = connector.await_args.args
    assert config.login_attribute == "uid"
    assert bind_secret.get_secret_value() == bind_password
    assert submitted.login == "directory-user"
    assert submitted.password.get_secret_value() == credentials["password"]

    profile = (await api_client.get("/api/v1/users/me")).json()
    assert profile["email"] == email
    assert profile["is_admin"] is False
    async with session_factory() as session:
        link = await session.get(ExternalIdentity, (provider_id, subject))
        assert link is not None
        assert str(link.user_id) == profile["id"]
        user = await session.get(User, link.user_id)
        assert user.hashed_password is None
        assert user.email_confirmed is True

    setup = await api_client.post("/api/v1/auth/mfa/enable")
    assert setup.status_code == 200, setup.text
    secret = parse_qs(urlsplit(setup.json()["uri"]).query)["secret"][0]
    verified = await api_client.post(
        "/api/v1/auth/mfa/verify",
        json={"challenge_token": setup.json()["challenge_token"], "code": totp_clock.code(secret)},
    )
    assert verified.status_code == 200, verified.text
    totp_clock.advance()
    assert (await api_client.post("/api/v1/auth/logout")).status_code == 204

    local_attempt = await api_client.post(
        "/api/v1/auth/login", json={"login": email, "password": credentials["password"]}
    )
    assert local_attempt.status_code == 401, local_attempt.text
    reset = await api_client.post("/api/v1/auth/reset-password", json={"email": email})
    assert reset.status_code == 200, reset.text
    assert mailbox.messages == []

    # The directory can rename the login and change its email while keeping the same entryUUID.
    connector.return_value = ExternalPrincipal(subject, "renamed@example.com", "new-login")
    login = await api_client.post("/api/v1/auth/login", json=credentials | {"login": "new-login"})
    assert login.status_code == 200, login.text
    assert (await api_client.get("/api/v1/users/me")).status_code == 401
    verified = await api_client.post(
        "/api/v1/auth/mfa/verify",
        json={"challenge_token": login.json()["challenge_token"], "code": totp_clock.code(secret)},
    )
    assert verified.status_code == 200, verified.text
    assert (await api_client.get("/api/v1/users/me")).json()["id"] == profile["id"]


async def test_ldap_email_match_does_not_link_existing_iam_account(
    api_client, ldap_provider, account_factory, session_factory, mocker
):
    admin = await account_factory(role="admin")
    subject = str(uuid4())
    provider_id, _ = ldap_provider
    mocker.patch.object(
        LDAPConnector, "authenticate", return_value=ExternalPrincipal(subject, admin.email, "directory-user")
    )
    response = await api_client.post(
        "/api/v1/auth/login", json={"provider_id": provider_id, "login": "directory-user", "password": token_urlsafe()}
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"] == "external_identity_email_conflict"
    assert (await api_client.get("/api/v1/users/me")).status_code == 401
    async with session_factory() as session:
        assert await session.get(ExternalIdentity, (provider_id, subject)) is None


@pytest.mark.usefixtures("concurrent_session_factory")
async def test_failed_ldap_link_rolls_back_user(
    api_client, ldap_provider, session_factory, created_account_ids, mocker
):
    provider_id, _ = ldap_provider
    subject = str(uuid4())
    email = f"it-{uuid4().hex}@example.com"
    mocker.patch.object(LDAPConnector, "authenticate", return_value=ExternalPrincipal(subject, email, "directory-user"))
    add_link = mocker.patch.object(ExternalIdentityRepository, "add", side_effect=RuntimeError("Link write failed"))

    response = await api_client.post(
        "/api/v1/auth/login", json={"provider_id": provider_id, "login": "directory-user", "password": token_urlsafe()}
    )

    async with session_factory() as session:
        user_id = await session.scalar(select(User.id).where(User.email == email))
        if user_id is not None:
            created_account_ids.add(user_id)
        assert user_id is None
        assert await session.get(ExternalIdentity, (provider_id, subject)) is None
    assert response.status_code == 500
    add_link.assert_called_once()


@pytest.mark.usefixtures("concurrent_session_factory")
async def test_concurrent_ldap_first_sign_ins_share_one_link(api_client, ldap_provider, session_factory, mocker):
    provider_id, _ = ldap_provider
    subject = str(uuid4())
    email = f"it-{uuid4().hex}@example.com"
    barrier = asyncio.Barrier(2)

    async def verify_directory_credentials(*args):
        await barrier.wait()
        return ExternalPrincipal(subject, email, "directory-user")

    mocker.patch.object(LDAPConnector, "authenticate", side_effect=verify_directory_credentials)
    await api_client.get("/api/v1/auth/csrf")
    payload = {"provider_id": provider_id, "login": "directory-user", "password": token_urlsafe()}
    responses = await asyncio.wait_for(
        asyncio.gather(*(api_client.post("/api/v1/auth/login", json=payload) for _ in range(2))), timeout=8
    )
    assert [response.status_code for response in responses] == [200, 200], [response.text for response in responses]
    async with session_factory() as session:
        users = (await session.scalars(select(User).where(User.email == email))).all()
        assert len(users) == 1
        link = await session.get(ExternalIdentity, (provider_id, subject))
        assert link.user_id == users[0].id


@pytest.mark.usefixtures("concurrent_session_factory")
async def test_provider_config_changed_during_bind_prevents_provisioning(
    api_client, ldap_provider, session_factory, mocker
):
    provider_id, _ = ldap_provider
    subject = str(uuid4())
    email = f"it-{uuid4().hex}@example.com"
    load_provider = mocker.spy(IdentityProviderRepository, "get_by_id")

    async def verify_directory_credentials(*args):
        async with session_factory.begin() as session:
            provider = await session.get(IdentityProvider, provider_id)
            provider.config = provider.config | {"timeout": 9}
        return ExternalPrincipal(subject, email, "directory-user")

    mocker.patch.object(LDAPConnector, "authenticate", side_effect=verify_directory_credentials)
    payload = {"provider_id": provider_id, "login": "directory-user", "password": token_urlsafe()}
    response = await asyncio.wait_for(api_client.post("/api/v1/auth/login", json=payload), timeout=8)
    assert response.status_code == 503, response.text
    assert response.json()["error"] == "identity_provider_unavailable"
    assert load_provider.await_args.kwargs["for_update"] is True
    async with session_factory() as session:
        assert await session.get(ExternalIdentity, (provider_id, subject)) is None
        assert await session.scalar(select(User).where(User.email == email)) is None


async def test_discovery_only_exposes_enabled_ldap_providers(
    api_app, api_client, ldap_provider, session_factory, test_settings, mocker
):
    provider_id, _ = ldap_provider
    ad_provider_id = f"it-ad-{uuid4().hex}"
    oidc_provider_id = f"it-oidc-{uuid4().hex}"
    async with session_factory.begin() as session:
        ldap = await session.get(IdentityProvider, provider_id)
        ad_config = dict(ldap.config, profile="active_directory")
        ad_config.pop("login_attribute")
        session.add(
            IdentityProvider(
                id=ad_provider_id,
                name="Active Directory",
                protocol=ProviderProtocol.LDAP,
                enabled=True,
                config=ad_config,
                encrypted_secret=ldap.encrypted_secret,
            )
        )
        session.add(
            IdentityProvider(
                id=oidc_provider_id,
                name="OIDC",
                enabled=True,
                protocol=ProviderProtocol.OIDC,
                encrypted_secret="unreadable-to-the-client",
                config={"issuer": "https://id.example.com", "client_id": "iam"},
            )
        )

    discovered = await api_client.get("/api/v1/auth/login-providers")
    assert discovered.status_code == 200, discovered.text
    payload = discovered.json()
    assert payload["count"] == len(payload["data"])
    providers = {item["id"]: item for item in payload["data"]}
    assert providers[provider_id] == {
        "id": provider_id,
        "name": "Directory",
        "protocol": "ldap",
        "login_attribute": "uid",
    }
    assert providers[ad_provider_id] == {
        "id": ad_provider_id,
        "name": "Active Directory",
        "protocol": "ldap",
        "login_attribute": "userPrincipalName",
    }
    assert oidc_provider_id not in providers
    async with session_factory() as session:
        user_service = get_user_service(session, api_app.state.hasher)
        source = await get_identity_service(test_settings, session, user_service).resolve_login_source(oidc_provider_id)
        assert source is not None
        assert isinstance(source.config, OIDCConfig)

    async with session_factory.begin() as session:
        provider = await session.get(IdentityProvider, provider_id)
        provider.enabled = False
        ad_provider = await session.get(IdentityProvider, ad_provider_id)
        ad_provider.config = ad_provider.config | {"login_attribute": "uid"}

    connector = mocker.patch.object(LDAPConnector, "authenticate")
    for unavailable_id in (provider_id, oidc_provider_id):
        result = await api_client.post(
            "/api/v1/auth/login",
            json={"provider_id": unavailable_id, "login": "directory-user", "password": token_urlsafe()},
        )
        assert result.status_code == 503, result.text
    connector.assert_not_awaited()
    discovered = await api_client.get("/api/v1/auth/login-providers")
    assert discovered.status_code == 200, discovered.text
    payload = discovered.json()
    assert payload["count"] == len(payload["data"])
    assert {provider_id, ad_provider_id, oidc_provider_id}.isdisjoint(item["id"] for item in payload["data"])
