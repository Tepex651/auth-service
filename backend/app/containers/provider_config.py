from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.containers.enums import ProviderProtocol

type Host = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=253)]
type DN = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]


class ProviderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    protocol: ClassVar[ProviderProtocol]


class LDAPConfig(ProviderConfig):
    protocol: ClassVar[ProviderProtocol] = ProviderProtocol.LDAP

    host: Host
    port: int = Field(default=636, ge=1, le=65535)
    base_dn: DN
    bind_dn: DN
    login_attribute: Literal["mail", "uid"] = "mail"
    timeout: int = Field(default=3, ge=1, le=15)


class OIDCConfig(ProviderConfig):
    protocol: ClassVar[ProviderProtocol] = ProviderProtocol.OIDC

    issuer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
    client_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class SAMLConfig(ProviderConfig):
    protocol: ClassVar[ProviderProtocol] = ProviderProtocol.SAML

    entity_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1024)]
    sso_url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]
    signing_certificate: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16384)]
