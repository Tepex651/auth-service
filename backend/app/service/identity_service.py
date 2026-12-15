from collections.abc import Sequence

from pydantic import SecretStr

from app.containers.enums import ProviderProtocol
from app.containers.provider_config import LDAPConfig, OIDCConfig, SAMLConfig
from app.db.models.identity_provider import IdentityProvider
from app.exceptions.identity import (
    IdentityProviderAlreadyExists,
    IdentityProviderInUse,
    IdentityProviderNotFound,
    IdentityProviderSecretRequired,
)
from app.repository.identity_provider import IdentityProviderRepository
from app.security.password.encryption import Encryption


class IdentityService:
    def __init__(self, provider_repository: IdentityProviderRepository, encryption: Encryption) -> None:
        self.provider_repository = provider_repository
        self.encryption = encryption

    async def create_provider(
        self,
        *,
        provider_id: str,
        name: str,
        enabled: bool,
        config: LDAPConfig | OIDCConfig | SAMLConfig,
        secret: SecretStr | None,
    ) -> IdentityProvider:
        plaintext = secret.get_secret_value() if secret is not None else None
        if config.protocol is not ProviderProtocol.SAML and not plaintext:
            raise IdentityProviderSecretRequired()

        provider = await self.provider_repository.insert(
            provider_id=provider_id,
            name=name,
            enabled=enabled,
            config=config,
            encrypted_secret=self.encryption.encrypt(plaintext) if plaintext else None,
        )
        if provider is None:
            raise IdentityProviderAlreadyExists()
        return provider

    async def get_providers(
        self, *, limit: int = 100, offset: int = 0, sort_order: str = "asc"
    ) -> tuple[Sequence[IdentityProvider], int]:
        return await self.provider_repository.list(limit=limit, offset=offset, sort_by="id", sort_order=sort_order)

    async def get_provider(self, provider_id: str) -> IdentityProvider:
        provider = await self.provider_repository.get_by_id(provider_id)
        if provider is None:
            raise IdentityProviderNotFound()
        return provider

    async def delete_provider(self, provider_id: str) -> None:
        provider = await self.provider_repository.get_by_id(provider_id, for_update=True)
        if provider is None:
            raise IdentityProviderNotFound()
        if await self.provider_repository.has_external_identities(provider_id):
            raise IdentityProviderInUse()
        await self.provider_repository.delete(provider)
