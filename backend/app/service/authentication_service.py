import structlog
from cryptography.fernet import InvalidToken
from pydantic import SecretStr

from app.clients.ldap_connector import LDAPConnector
from app.containers.auth import AuthResult, AuthTokens
from app.containers.enums import ChallengeType
from app.containers.identity import (
    LoginCredentials,
    ProviderLoginSource,
    VerifiedExternal,
    VerifiedLocal,
    VerifiedPrincipal,
)
from app.containers.mfa import MFAVerificationRequired
from app.containers.provider_config import LDAPConfig
from app.db.models.challenge import Challenge
from app.db.models.user import User
from app.exceptions.auth import AccountDisabled
from app.exceptions.identity import IdentityProviderUnavailable
from app.security.password.encryption import Encryption
from app.service.challenge_service import ChallengeService
from app.service.token_service import TokenService
from app.service.user_service import UserService


class AuthenticationService:
    def __init__(
        self,
        user_service: UserService,
        token_service: TokenService,
        challenge_service: ChallengeService,
        ldap_connector: LDAPConnector,
        encryption: Encryption,
    ) -> None:
        self.user_service = user_service
        self.token_service = token_service
        self.challenge_service = challenge_service
        self.ldap_connector = ldap_connector
        self.encryption = encryption
        self.logger = structlog.get_logger(__name__)

    async def verify_credentials(
        self, source: ProviderLoginSource | None, credentials: LoginCredentials
    ) -> VerifiedPrincipal:
        if source is None:
            user = await self.user_service.authenticate(email=credentials.login, password=credentials.password)
            return VerifiedLocal(user)

        if not isinstance(source.config, LDAPConfig) or source.encrypted_secret is None:
            raise IdentityProviderUnavailable()
        try:
            bind_password = SecretStr(self.encryption.decrypt(source.encrypted_secret))
        except InvalidToken:
            raise IdentityProviderUnavailable() from None
        principal = await self.ldap_connector.authenticate(source.config, bind_password, credentials)
        return VerifiedExternal(source, principal)

    async def continue_login(self, user: User) -> AuthResult:
        self._require_active_account(user)
        if user.mfa_enabled:
            challenge_token = await self.challenge_service.start_challenge(
                challenge_type=ChallengeType.LOGIN, user_id=user.id
            )
            return MFAVerificationRequired(challenge_token=challenge_token)
        return await self._complete_login(user)

    async def complete_login_after_mfa(self, challenge: Challenge) -> AuthTokens:
        user = await self.user_service.get_user(challenge.user_id)
        self._require_active_account(user)
        tokens = await self._complete_login(user)
        await self.challenge_service.finish_challenge(challenge_selector=challenge.selector)
        return tokens

    async def _complete_login(self, user: User) -> AuthTokens:
        await self.user_service.update_last_login_now(user_id=user.id)
        tokens = await self.token_service.issue_tokens(user_id=user.id, is_admin=user.is_admin)
        self.logger.info("User logged in", user_id=user.id)
        return tokens

    @staticmethod
    def _require_active_account(user: User) -> None:
        if not user.active or not user.email_confirmed:
            raise AccountDisabled()
