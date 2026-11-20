from dataclasses import dataclass
from uuid import UUID

from app.containers.mfa import MFAVerificationRequired


@dataclass(frozen=True)
class GeneratedToken:
    value: str
    expires_in: int


@dataclass(frozen=True)
class AuthContext:
    user_id: UUID
    is_admin: bool


@dataclass
class AuthTokens:
    access_token: GeneratedToken
    refresh_token: GeneratedToken


AuthResult = AuthTokens | MFAVerificationRequired
