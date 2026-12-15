from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.containers.enums import ProviderProtocol
from app.containers.provider_config import ProviderConfig
from app.db.models.external_identity import ExternalIdentity
from app.db.models.identity_provider import IdentityProvider
from app.repository.base import BaseRepository


class IdentityProviderRepository(BaseRepository[IdentityProvider]):
    """Persist provider configurations and query available sign-in providers."""

    model = IdentityProvider

    async def insert(
        self, *, provider_id: str, name: str, enabled: bool, config: ProviderConfig, encrypted_secret: str | None
    ) -> IdentityProvider | None:
        stmt = (
            insert(IdentityProvider)
            .values(
                id=provider_id,
                protocol=config.protocol,
                name=name,
                enabled=enabled,
                config=config.model_dump(mode="json", exclude_none=True),
                encrypted_secret=encrypted_secret,
            )
            .on_conflict_do_nothing(index_elements=[IdentityProvider.id])
            .returning(IdentityProvider)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_id(self, provider_id: str, *, for_update: bool = False) -> IdentityProvider | None:
        return await self.session.get(
            IdentityProvider, provider_id, with_for_update=for_update, populate_existing=for_update
        )

    async def get_enabled_ldap_login_options(self) -> Sequence[tuple[str, str, str | None]]:
        stmt = (
            select(IdentityProvider.id, IdentityProvider.name, IdentityProvider.config["login_attribute"].as_string())
            .where(IdentityProvider.enabled.is_(True), IdentityProvider.protocol == ProviderProtocol.LDAP)
            .order_by(IdentityProvider.id)
        )
        return (await self.session.execute(stmt)).tuples().all()

    async def has_external_identities(self, provider_id: str) -> bool:
        links = select(ExternalIdentity.provider_id).where(ExternalIdentity.provider_id == provider_id)
        return bool(await self.session.scalar(select(links.exists())))

    async def delete(self, provider: IdentityProvider) -> None:
        await self.session.delete(provider)
