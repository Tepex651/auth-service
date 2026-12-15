from secrets import token_urlsafe
from uuid import uuid4

import pytest
import pytest_asyncio

from app.containers.enums import ProviderProtocol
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


@pytest_asyncio.fixture(loop_scope="session")
async def admin(api_client, account_factory, access_token_factory):
    account = await account_factory(role="admin")
    api_client.cookies.set("access_token", access_token_factory(account, is_admin=True))
    return account


@pytest.mark.parametrize(
    "protocol,config,with_secret",
    [("ldap", LDAP_CONFIG, True), ("oidc", OIDC_CONFIG, True), ("saml", SAML_CONFIG, False)],
)
async def test_admin_provider_lifecycle(
    admin, api_client, session_factory, test_settings, protocol, config, with_secret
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
    assert (await api_client.get(path)).json() == response

    listed = await api_client.get(PROVIDERS)
    assert listed.json()["count"] == before.json()["count"] + 1
    assert response in listed.json()["data"]

    async with session_factory() as session:
        provider = await session.get(IdentityProvider, provider_id)
        assert provider is not None
        assert provider.protocol is ProviderProtocol(protocol)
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
    assert (await api_client.get(path)).status_code == 200
    async with session_factory() as session:
        link = await session.get(ExternalIdentity, (provider_id, subject_id))
        assert link is not None
        assert link.user_id == admin.id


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
    for method, url in (("GET", PROVIDERS), ("POST", PROVIDERS), ("GET", path), ("DELETE", path)):
        response = await api_client.request(method, url)
        assert response.status_code == 403, response.text
