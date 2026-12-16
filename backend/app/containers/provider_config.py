import re
from typing import Annotated, ClassVar, Self, TypedDict

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
    with_config,
)

from app.containers.enums import LDAPLoginAttribute, LDAPProfile, ProviderProtocol

type Host = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=253)]
type DN = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
type LDAPTimeout = Annotated[int, Field(ge=1, le=15)]
ProviderName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ProviderSecret = Annotated[SecretStr, Field(min_length=1, max_length=4096)]

_PEM_CERTIFICATES = re.compile(r"(?:-----BEGIN CERTIFICATE-----\r?\n[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----\s*)+")
_LDAP_LOGIN_ATTRIBUTES = {
    LDAPProfile.OPENLDAP: (LDAPLoginAttribute.MAIL, LDAPLoginAttribute.UID),
    LDAPProfile.ACTIVE_DIRECTORY: (LDAPLoginAttribute.USER_PRINCIPAL_NAME, LDAPLoginAttribute.SAM_ACCOUNT_NAME),
}


def validate_ca_certificate_pem(value: str) -> str:
    error_message = "Upload a PEM file containing only CA certificates."
    if not _PEM_CERTIFICATES.fullmatch(value):
        raise ValueError(error_message)
    try:
        certificates = x509.load_pem_x509_certificates(value.encode("ascii"))
        ca_certificates_only = all(
            cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca for cert in certificates
        )
    except (ValueError, x509.ExtensionNotFound, x509.DuplicateExtension, x509.UnsupportedGeneralNameType):
        raise ValueError(error_message) from None
    if not ca_certificates_only:
        raise ValueError(error_message)
    return "".join(cert.public_bytes(Encoding.PEM).decode("ascii") for cert in certificates)


type CACertificatePEM = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=32 * 1024),
    AfterValidator(validate_ca_certificate_pem),
]


class ProviderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    protocol: ClassVar[ProviderProtocol]


class LDAPConfig(ProviderConfig):
    protocol: ClassVar[ProviderProtocol] = ProviderProtocol.LDAP

    profile: LDAPProfile = LDAPProfile.OPENLDAP
    host: Host
    port: int = Field(default=636, ge=1, le=65535)
    base_dn: DN
    bind_dn: DN
    login_attribute: LDAPLoginAttribute = Field(default_factory=lambda data: _LDAP_LOGIN_ATTRIBUTES[data["profile"]][0])
    timeout: LDAPTimeout = 3
    ca_certificate_pem: CACertificatePEM | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_login_attribute(self) -> Self:
        allowed = _LDAP_LOGIN_ATTRIBUTES[self.profile]
        if self.login_attribute not in allowed:
            raise ValueError(f"Login attribute for {self.profile} must be one of: {', '.join(allowed)}")
        return self


class OIDCConfig(ProviderConfig):
    protocol: ClassVar[ProviderProtocol] = ProviderProtocol.OIDC

    issuer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
    client_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class SAMLConfig(ProviderConfig):
    protocol: ClassVar[ProviderProtocol] = ProviderProtocol.SAML

    entity_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1024)]
    sso_url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]
    signing_certificate: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16384)]


@with_config(ConfigDict(extra="forbid"))
class ProviderUpdate(TypedDict, total=False):
    name: ProviderName
    enabled: bool
    secret: ProviderSecret | None


@with_config(ConfigDict(extra="forbid"))
class LDAPConfigPatch(TypedDict, total=False):
    bind_dn: DN
    login_attribute: LDAPLoginAttribute
    timeout: LDAPTimeout
    ca_certificate_pem: CACertificatePEM | None
