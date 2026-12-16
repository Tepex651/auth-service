from typing import Annotated, Self

from pydantic import Field, JsonValue

from app.api.v1.schemas.base import BaseResponseSchema, ListResponse
from app.containers.enums import LDAPLoginAttribute, ProviderProtocol
from app.containers.provider_config import LDAPConfig
from app.db.models.identity_provider import IdentityProvider


class IdentityProviderResponse(BaseResponseSchema):
    id: str
    protocol: ProviderProtocol
    name: str
    enabled: bool
    config: Annotated[LDAPConfig | dict[str, JsonValue], Field(union_mode="left_to_right")]


class IdentityProviderListResponse(ListResponse[IdentityProviderResponse]):
    pass


class IdentityProviderDetailResponse(IdentityProviderResponse):
    has_linked_accounts: bool


class LoginProviderResponse(BaseResponseSchema):
    id: str
    name: str
    protocol: ProviderProtocol
    login_attribute: LDAPLoginAttribute | None

    @classmethod
    def from_provider(cls, provider: IdentityProvider) -> Self:
        login_attribute = None
        if provider.protocol is ProviderProtocol.LDAP:
            login_attribute = LDAPConfig.model_validate(provider.config).login_attribute
        return cls(id=provider.id, name=provider.name, protocol=provider.protocol, login_attribute=login_attribute)
