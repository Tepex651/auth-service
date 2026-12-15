from dataclasses import dataclass, field

from pydantic import SecretStr

from app.containers.provider_config import LDAPConfig, OIDCConfig, SAMLConfig
from app.db.models.user import User


@dataclass(frozen=True)
class LoginCredentials:
    login: str
    password: SecretStr


@dataclass(frozen=True)
class ProviderLoginSource:
    provider_id: str
    config: LDAPConfig | OIDCConfig | SAMLConfig
    encrypted_secret: str | None = field(repr=False)


@dataclass(frozen=True)
class ExternalPrincipal:
    subject_id: str
    email: str | None
    username: str | None


@dataclass(frozen=True)
class VerifiedLocal:
    user: User


@dataclass(frozen=True)
class VerifiedExternal:
    source: ProviderLoginSource
    principal: ExternalPrincipal


type VerifiedPrincipal = VerifiedLocal | VerifiedExternal
