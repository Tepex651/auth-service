from typing import Annotated, Literal

from pydantic import ConfigDict, Field, SecretStr, StringConstraints

from app.api.v1.schemas.base import BaseQuerySchema, BaseRequestSchema
from app.containers.enums import ProviderProtocol
from app.containers.provider_config import LDAPConfig, OIDCConfig, SAMLConfig

ProviderID = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]*$")]
ProviderSecret = Annotated[SecretStr, Field(min_length=1, max_length=4096)]


class CreateProviderRequest(BaseRequestSchema):
    model_config = ConfigDict(extra="forbid")

    id: ProviderID
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    enabled: bool = True


class CreateLDAPProviderRequest(CreateProviderRequest):
    protocol: Literal[ProviderProtocol.LDAP]
    config: LDAPConfig
    secret: ProviderSecret


class CreateOIDCProviderRequest(CreateProviderRequest):
    protocol: Literal[ProviderProtocol.OIDC]
    config: OIDCConfig
    secret: ProviderSecret


class CreateSAMLProviderRequest(CreateProviderRequest):
    protocol: Literal[ProviderProtocol.SAML]
    config: SAMLConfig
    secret: ProviderSecret | None = None


CreateIdentityProviderRequest = Annotated[
    CreateLDAPProviderRequest | CreateOIDCProviderRequest | CreateSAMLProviderRequest,
    Field(discriminator="protocol"),
]


class IdentityProviderListQuery(BaseQuerySchema):
    limit: int = Field(100, ge=1, le=1000)
    offset: int = Field(0, ge=0)
