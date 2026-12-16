from collections.abc import Sequence
from datetime import UTC, datetime

from pydantic import SecretStr, ValidationError

from app.constants import USER_EMAIL_MAX_LENGTH, USERNAME_MAX_LENGTH
from app.containers.enums import ProviderProtocol
from app.containers.identity import ProviderLoginSource, VerifiedLocal, VerifiedPrincipal
from app.containers.provider_config import LDAPConfig, LDAPConfigPatch, OIDCConfig, ProviderUpdate, SAMLConfig
from app.containers.user import CreateUserData
from app.db.models.identity_provider import IdentityProvider
from app.db.models.user import User
from app.exceptions.identity import (
    ExternalIdentityEmailConflict,
    ExternalIdentityEmailRequired,
    IdentityProviderAlreadyExists,
    IdentityProviderInUse,
    IdentityProviderNotFound,
    IdentityProviderSecretRequired,
    IdentityProviderUnavailable,
    InvalidIdentityProviderConfiguration,
)
from app.exceptions.user import UserAlreadyExists
from app.repository.external_identity import ExternalIdentityRepository
from app.repository.identity_provider import IdentityProviderRepository
from app.security.password.encryption import Encryption
from app.service.user_service import UserService

_CONFIG_MODELS = {
    ProviderProtocol.LDAP: LDAPConfig,
    ProviderProtocol.OIDC: OIDCConfig,
    ProviderProtocol.SAML: SAMLConfig,
}


class IdentityService:
    def __init__(
        self,
        provider_repository: IdentityProviderRepository,
        external_identity_repository: ExternalIdentityRepository,
        user_service: UserService,
        encryption: Encryption,
    ) -> None:
        self.provider_repository = provider_repository
        self.external_identity_repository = external_identity_repository
        self.user_service = user_service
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

    async def get_provider(self, provider_id: str) -> tuple[IdentityProvider, bool]:
        provider = await self.provider_repository.get_by_id(provider_id)
        if provider is None:
            raise IdentityProviderNotFound()
        return provider, await self.provider_repository.has_external_identities(provider_id)

    async def update_provider(self, provider_id: str, changes: ProviderUpdate) -> IdentityProvider:
        provider = await self.provider_repository.get_by_id(provider_id, for_update=True)
        if provider is None:
            raise IdentityProviderNotFound()

        encrypted_secret = provider.encrypted_secret
        if "secret" in changes:
            secret = changes["secret"]
            if secret is None and provider.protocol is not ProviderProtocol.SAML:
                raise IdentityProviderSecretRequired()
            encrypted_secret = self.encryption.encrypt(secret.get_secret_value()) if secret is not None else None

        provider.name = changes.get("name", provider.name)
        provider.enabled = changes.get("enabled", provider.enabled)
        provider.encrypted_secret = encrypted_secret
        return provider

    async def replace_provider_config(
        self, provider_id: str, config: LDAPConfig | OIDCConfig | SAMLConfig
    ) -> IdentityProvider:
        provider = await self.provider_repository.get_by_id(provider_id, for_update=True)
        if provider is None:
            raise IdentityProviderNotFound()
        if config.protocol is not provider.protocol:
            raise InvalidIdentityProviderConfiguration("The configuration must match the provider's protocol.")

        if await self.provider_repository.has_external_identities(provider_id):
            raise IdentityProviderInUse(
                "The full configuration cannot be replaced while this provider has linked accounts."
            )

        provider.config = config.model_dump(mode="json", exclude_none=True)
        return provider

    async def patch_ldap_config(self, provider_id: str, changes: LDAPConfigPatch) -> IdentityProvider:
        provider = await self.provider_repository.get_by_id(provider_id, for_update=True)
        if provider is None:
            raise IdentityProviderNotFound()
        if provider.protocol is not ProviderProtocol.LDAP:
            raise InvalidIdentityProviderConfiguration(
                "Partial configuration updates are available for LDAP providers."
            )

        try:
            config = LDAPConfig.model_validate(provider.config | changes)
        except ValidationError as error:
            raise InvalidIdentityProviderConfiguration(error.errors(include_input=False)[0]["msg"]) from None
        provider.config = config.model_dump(mode="json", exclude_none=True)
        return provider

    async def delete_provider(self, provider_id: str) -> None:
        provider = await self.provider_repository.get_by_id(provider_id, for_update=True)
        if provider is None:
            raise IdentityProviderNotFound()
        if await self.provider_repository.has_external_identities(provider_id):
            raise IdentityProviderInUse()
        await self.provider_repository.delete(provider)

    async def get_login_providers(self) -> Sequence[IdentityProvider]:
        return await self.provider_repository.get_enabled_by_protocols((ProviderProtocol.LDAP,))

    async def resolve_login_source(
        self, provider_id: str | None, *, for_update: bool = False
    ) -> ProviderLoginSource | None:
        if provider_id is None:
            return None
        provider = await self.provider_repository.get_by_id(provider_id, for_update=for_update)
        if provider is None or not provider.enabled:
            raise IdentityProviderUnavailable()
        if provider.encrypted_secret is None and provider.protocol is not ProviderProtocol.SAML:
            raise IdentityProviderUnavailable()
        try:
            config = _CONFIG_MODELS[provider.protocol].model_validate(provider.config)
        except ValidationError:
            raise IdentityProviderUnavailable() from None
        return ProviderLoginSource(provider.id, config, provider.encrypted_secret)

    async def resolve_user(self, verified: VerifiedPrincipal) -> User:
        if isinstance(verified, VerifiedLocal):
            return verified.user

        provider_id = verified.source.provider_id
        # Lock after the directory call. Deletion and concurrent first sign-ins use the same provider lock.
        if await self.resolve_login_source(provider_id, for_update=True) != verified.source:
            raise IdentityProviderUnavailable()

        principal = verified.principal
        subject_id = principal.subject_id
        if user := await self.external_identity_repository.get_user(provider_id, subject_id):
            return user

        email = principal.email
        if email is None or len(email) > USER_EMAIL_MAX_LENGTH:
            raise ExternalIdentityEmailRequired()
        user_data = CreateUserData(
            username=(principal.username or email.split("@", 1)[0])[:USERNAME_MAX_LENGTH],
            email=email,
            email_confirmed_at=datetime.now(UTC),
        )
        try:
            user = await self.user_service.create_user(user_data)
        except UserAlreadyExists as error:
            raise ExternalIdentityEmailConflict() from error
        self.external_identity_repository.add(provider_id, subject_id, user)
        return user
