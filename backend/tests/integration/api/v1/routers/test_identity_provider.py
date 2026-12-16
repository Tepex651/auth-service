from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from uuid import uuid4

import pytest
import pytest_asyncio
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding
from sqlalchemy import delete

from app.clients.ldap_connector import LDAPConnector
from app.containers.enums import LDAPProfile, ProviderProtocol
from app.containers.identity import ExternalPrincipal
from app.db.models.external_identity import ExternalIdentity
from app.db.models.identity_provider import IdentityProvider
from app.security.password.encryption import Encryption

pytestmark = [pytest.mark.postgres, pytest.mark.asyncio(loop_scope="session")]

PROVIDERS = "/api/v1/identity-providers"
LDAP_CONFIG = {"host": "ldap.example.com", "base_dn": "dc=example,dc=com", "bind_dn": "cn=reader,dc=example,dc=com"}
OIDC_CONFIG = {"issuer": "https://id.example.com", "client_id": "iam"}
SAML_CONFIG = {
    "entity_id": "https://id.example.com/saml",
    "sso_url": "https://id.example.com/sso",
    "signing_certificate": "public-certificate",
}


def certificate_pem(*, ca=True):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Test issuer")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return certificate.public_bytes(Encoding.PEM).decode("ascii")


@pytest_asyncio.fixture(loop_scope="session")
async def admin(api_client, account_factory, access_token_factory):
    account = await account_factory(role="admin")
    api_client.cookies.set("access_token", access_token_factory(account, is_admin=True))
    return account


@pytest.mark.parametrize(
    "protocol,config,config_changes,with_secret",
    [
        ("ldap", LDAP_CONFIG, {"timeout": 5}, True),
        ("oidc", OIDC_CONFIG, {"client_id": "new-client"}, True),
        ("saml", SAML_CONFIG, {"sso_url": "https://id.example.com/updated-sso"}, False),
    ],
)
async def test_admin_provider_lifecycle(
    admin, api_client, session_factory, test_settings, protocol, config, config_changes, with_secret
):
    provider_id = f"it-{uuid4().hex}"
    path = f"{PROVIDERS}/{provider_id}"
    payload = {"id": provider_id, "name": "Test provider", "enabled": False, "protocol": protocol, "config": config}
    secret = token_urlsafe() if with_secret else None
    if secret is not None:
        payload["secret"] = secret

    before = await api_client.get(PROVIDERS)
    created = await api_client.post(PROVIDERS, json=payload)
    assert created.status_code == 201, created.text
    response = created.json()
    assert set(response) == {"id", "name", "enabled", "protocol", "config"}
    assert response["protocol"] == protocol
    assert response["enabled"] is False
    assert config.items() <= response["config"].items()
    assert (await api_client.get(path)).json() == response | {"has_linked_accounts": False}

    listed = await api_client.get(PROVIDERS)
    assert listed.json()["count"] == before.json()["count"] + 1
    assert response in listed.json()["data"]

    replacement = config | config_changes
    replaced = await api_client.put(f"{path}/config", json=replacement)
    assert replaced.status_code == 200, replaced.text
    assert replacement.items() <= replaced.json()["config"].items()

    async with session_factory() as session:
        provider = await session.get(IdentityProvider, provider_id)
        assert provider is not None
        assert provider.protocol is ProviderProtocol(protocol)
        assert provider.config == replaced.json()["config"]
        if secret is None:
            assert provider.encrypted_secret is None
        else:
            assert provider.encrypted_secret is not None
            assert provider.encrypted_secret != secret
            assert Encryption(test_settings.app.encryption_current_key).decrypt(provider.encrypted_secret) == secret

    duplicate = await api_client.post(PROVIDERS, json=payload)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"] == "identity_provider_already_exists"

    deleted = await api_client.delete(path)
    assert deleted.status_code == 204, deleted.text
    assert deleted.content == b""
    for result in (await api_client.get(path), await api_client.delete(path)):
        assert result.status_code == 404
        assert result.json()["error"] == "identity_provider_not_found"


async def test_admin_cannot_delete_provider_with_external_identity(admin, api_client, session_factory):
    provider_id = f"it-{uuid4().hex}"
    subject_id = "oidc-opaque-subject"
    payload = {
        "id": provider_id,
        "name": "Linked provider",
        "protocol": "oidc",
        "config": OIDC_CONFIG,
        "secret": token_urlsafe(),
    }
    assert (await api_client.post(PROVIDERS, json=payload)).status_code == 201
    async with session_factory.begin() as session:
        session.add(ExternalIdentity(provider_id=provider_id, subject_id=subject_id, user_id=admin.id))

    path = f"{PROVIDERS}/{provider_id}"
    deleted = await api_client.delete(path)
    assert deleted.status_code == 409, deleted.text
    assert deleted.json()["error"] == "identity_provider_in_use"
    details = await api_client.get(path)
    assert details.status_code == 200, details.text
    assert details.json()["has_linked_accounts"] is True
    assert (await api_client.put(f"{path}/config", json=OIDC_CONFIG)).status_code == 409
    assert (await api_client.patch(f"{path}/config", json={"timeout": 5})).status_code == 422
    async with session_factory() as session:
        link = await session.get(ExternalIdentity, (provider_id, subject_id))
        assert link is not None
        assert link.user_id == admin.id


async def test_admin_updates_ldap_provider_and_can_reset_custom_ca(admin, api_client, session_factory, test_settings):
    provider_id = f"it-ldap-{uuid4().hex}"
    path = f"{PROVIDERS}/{provider_id}"
    config_path = f"{path}/config"
    ca = certificate_pem()
    created = await api_client.post(
        PROVIDERS,
        json={
            "id": provider_id,
            "name": "Directory",
            "protocol": "ldap",
            "config": LDAP_CONFIG | {"ca_certificate_pem": ca},
            "secret": token_urlsafe(),
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["config"]["ca_certificate_pem"] == ca
    subject_id = str(uuid4())
    async with session_factory.begin() as session:
        session.add(ExternalIdentity(provider_id=provider_id, subject_id=subject_id, user_id=admin.id))

    rotated_ca = certificate_pem()
    rotated_secret = token_urlsafe()
    updated = await api_client.patch(
        path,
        json={
            "name": "Updated directory",
            "enabled": False,
            "secret": rotated_secret,
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["config"] == created.json()["config"]
    assert (await api_client.patch(path, json={"config": LDAP_CONFIG})).status_code == 422

    changes = {
        "bind_dn": "cn=other-reader,dc=example,dc=com",
        "login_attribute": "uid",
        "timeout": 5,
        "ca_certificate_pem": rotated_ca,
    }
    updated = await api_client.patch(config_path, json=changes)
    assert updated.status_code == 200, updated.text
    response = updated.json()
    assert response["name"] == "Updated directory"
    assert response["enabled"] is False
    assert response["config"] == created.json()["config"] | changes
    assert "secret" not in response and "encrypted_secret" not in response

    wrong_ca = await api_client.patch(config_path, json={"ca_certificate_pem": certificate_pem(ca=False)})
    assert wrong_ca.status_code == 422, wrong_ca.text
    wrong_attribute = await api_client.patch(config_path, json={"login_attribute": "userPrincipalName"})
    assert wrong_attribute.status_code == 422, wrong_attribute.text
    for field, value in {"host": "new.example.com", "port": 1636, "base_dn": "dc=other", "profile": "openldap"}.items():
        forbidden = await api_client.patch(config_path, json={field: value})
        assert forbidden.status_code == 422, forbidden.text
    incomplete = await api_client.put(config_path, json={"timeout": 7})
    assert incomplete.status_code == 422, incomplete.text
    wrong_protocol = await api_client.put(config_path, json=OIDC_CONFIG)
    assert wrong_protocol.status_code == 422, wrong_protocol.text
    blocked = await api_client.put(config_path, json=response["config"])
    assert blocked.status_code == 409, blocked.text
    assert (await api_client.get(path)).json() == response | {"has_linked_accounts": True}

    cleared = await api_client.patch(config_path, json={"ca_certificate_pem": None})
    assert cleared.status_code == 200, cleared.text
    assert "ca_certificate_pem" not in cleared.json()["config"]
    assert cleared.json()["config"]["timeout"] == 5
    assert cleared.json()["config"]["bind_dn"] == changes["bind_dn"]
    async with session_factory() as session:
        provider = await session.get(IdentityProvider, provider_id)
        link = await session.get(ExternalIdentity, (provider_id, subject_id))
        assert Encryption(test_settings.app.encryption_current_key).decrypt(provider.encrypted_secret) == rotated_secret
        assert link.user_id == admin.id


async def test_ldap_profiles_with_legacy_config_and_linked_accounts(
    admin, api_client, access_token_factory, session_factory, mocker
):
    provider_id = f"it-ldap-{uuid4().hex}"
    path = f"{PROVIDERS}/{provider_id}"
    config_path = f"{path}/config"
    created = await api_client.post(
        PROVIDERS,
        json={
            "id": provider_id,
            "name": "Directory",
            "protocol": "ldap",
            "config": LDAP_CONFIG,
            "secret": token_urlsafe(),
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["config"]["profile"] == "openldap"

    async with session_factory.begin() as session:
        provider = await session.get(IdentityProvider, provider_id)
        provider.config = {key: value for key, value in provider.config.items() if key != "profile"}

    assert (await api_client.get(path)).json()["config"]["profile"] == "openldap"
    ad_config = LDAP_CONFIG | {"profile": "active_directory"}
    switched = await api_client.put(config_path, json=ad_config)
    assert switched.status_code == 200, switched.text
    assert switched.json()["config"]["login_attribute"] == "userPrincipalName"
    invalid = await api_client.put(config_path, json=ad_config | {"login_attribute": "uid"})
    assert invalid.status_code == 422, invalid.text
    providers = await api_client.get("/api/v1/auth/login-providers")
    assert providers.status_code == 200, providers.text
    assert {
        "id": provider_id,
        "name": "Directory",
        "protocol": "ldap",
        "login_attribute": "userPrincipalName",
    } in providers.json()["data"]

    subject = str(uuid4())
    email = f"it-{uuid4().hex}@example.com"
    connector = mocker.patch.object(LDAPConnector, "authenticate", return_value=ExternalPrincipal(subject, email, None))
    signed_in = await api_client.post(
        "/api/v1/auth/login", json={"provider_id": provider_id, "login": email, "password": token_urlsafe()}
    )
    assert signed_in.status_code == 200, signed_in.text
    assert connector.await_args.args[0].profile is LDAPProfile.ACTIVE_DIRECTORY
    api_client.cookies.clear()
    api_client.cookies.set("access_token", access_token_factory(admin, is_admin=True))

    blocked = await api_client.put(config_path, json=LDAP_CONFIG | {"profile": "openldap"})
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["error"] == "identity_provider_in_use"
    updated = await api_client.patch(config_path, json={"login_attribute": "sAMAccountName"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["config"]["profile"] == "active_directory"

    async with session_factory.begin() as session:
        assert await session.get(ExternalIdentity, (provider_id, subject)) is not None
        await session.execute(delete(ExternalIdentity).where(ExternalIdentity.provider_id == provider_id))

    assert (await api_client.get(path)).json()["has_linked_accounts"] is False
    switched_back = await api_client.put(config_path, json=LDAP_CONFIG | {"profile": "openldap"})
    assert switched_back.status_code == 200, switched_back.text
    assert switched_back.json()["config"]["profile"] == "openldap"
    assert switched_back.json()["config"]["login_attribute"] == "mail"


@pytest.mark.parametrize(
    "values",
    [
        {"config": OIDC_CONFIG, "secret": None},
        {"config": OIDC_CONFIG, "secret": ""},
        {"config": OIDC_CONFIG | {"client_secret": "unexpected"}},
        {"protocol": "other"},
    ],
)
async def test_create_provider_validates_protocol_config_and_secret(admin, api_client, values):
    payload = {
        "id": f"it-{uuid4().hex}",
        "name": "Invalid provider",
        "protocol": "oidc",
        "config": OIDC_CONFIG,
        "secret": token_urlsafe(),
    }
    response = await api_client.post(PROVIDERS, json=payload | values)
    assert response.status_code == 422, response.text
    assert response.json()["error"] == "validation_error"


async def test_provider_api_requires_current_admin(api_client, account_factory, access_token_factory):
    user = await account_factory()
    api_client.cookies.set("access_token", access_token_factory(user, is_admin=True))
    path = f"{PROVIDERS}/test-provider"
    for method, url in (
        ("GET", PROVIDERS),
        ("POST", PROVIDERS),
        ("GET", path),
        ("PATCH", path),
        ("PUT", f"{path}/config"),
        ("PATCH", f"{path}/config"),
        ("DELETE", path),
    ):
        response = await api_client.request(method, url)
        assert response.status_code == 403, response.text
