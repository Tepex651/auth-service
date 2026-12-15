from uuid import UUID

import structlog
from aiosmtplib.errors import SMTPException
from pydantic import EmailStr, SecretStr

from app.containers.auth import AuthResult, AuthTokens
from app.containers.enums import ChallengeType
from app.containers.mfa import MFAEnableRequired, MFAVerificationRequired
from app.containers.user import LocalUserRegistration
from app.db.models.challenge import Challenge
from app.db.models.user import User
from app.exceptions.auth import AccountDisabled, PasswordResetDeliveryFailed
from app.exceptions.challenge import InvalidChallengeToken
from app.exceptions.mfa import InvalidMFACode
from app.exceptions.rate_limit import RateLimitExceeded
from app.notification.email_notification import EmailNotification
from app.service.auth_rate_limiter import AuthRateLimiter
from app.service.challenge_service import ChallengeService
from app.service.mfa.service import MFAService
from app.service.token_service import TokenService
from app.service.user_service import UserService


class AuthService:
    """
    - Responsible for authentication flows
    - Creates new users during registration
    - Manages tokens
    - Handles password resets and email verification
    - Implemented MFA
    """

    def __init__(
        self,
        user_service: UserService,
        token_service: TokenService,
        challenge_service: ChallengeService,
        email_notification: EmailNotification,
        mfa_service: MFAService,
        rate_limiter: AuthRateLimiter,
    ) -> None:
        self.user_service = user_service
        self.token_service = token_service
        self.challenge_service = challenge_service
        self.email_notification = email_notification
        self.mfa_service = mfa_service
        self.rate_limiter = rate_limiter

        self.logger = structlog.get_logger(__name__)

        self._continue_fn_map = {
            ChallengeType.MFA_ENABLE: self._continue_mfa_enable,
            ChallengeType.MFA_DISABLE: self._continue_mfa_disable,
            ChallengeType.LOGIN: self._continue_login_after_mfa,
            ChallengeType.REFRESH: self._continue_refresh_after_mfa,
        }

    async def _get_session_user(self, user_id: UUID) -> User:
        user = await self.user_service.get_user(user_id)
        if not user.active or not user.email_confirmed:
            raise AccountDisabled()
        return user

    async def _complete_login(self, user_id: UUID) -> AuthTokens:
        user = await self._get_session_user(user_id)
        await self.user_service.update_last_login_now(user_id=user_id)
        tokens = await self.token_service.issue_tokens(user_id=user_id, is_admin=user.is_admin)
        self.logger.info("User logged in", user_id=user_id)

        return tokens

    async def _complete_refresh(self, user: User, refresh_token_id: UUID) -> AuthTokens:
        tokens = await self.token_service.rotate_tokens(
            refresh_token_id=refresh_token_id, user_id=user.id, is_admin=user.is_admin
        )
        self.logger.info("Token refreshed", user_id=user.id)

        return tokens

    async def _continue_login_after_mfa(self, challenge: Challenge) -> AuthTokens:
        tokens = await self._complete_login(user_id=challenge.user_id)
        await self.challenge_service.finish_challenge(challenge_selector=challenge.selector)

        return tokens

    async def _continue_mfa_enable(self, challenge: Challenge) -> None:
        await self.mfa_service.enable(user_id=challenge.user_id)
        await self.user_service.update_mfa_state(user_id=challenge.user_id, mfa_enabled=True)
        await self.challenge_service.finish_challenge(challenge_selector=challenge.selector)
        self.logger.info("MFA enabled", user_id=challenge.user_id, challenge_type=challenge.challenge_type)

    async def _continue_mfa_disable(self, challenge: Challenge) -> None:
        await self.mfa_service.remove(user_id=challenge.user_id)
        await self.user_service.update_mfa_state(user_id=challenge.user_id, mfa_enabled=False)
        await self.challenge_service.finish_challenge(challenge_selector=challenge.selector)
        self.logger.warning(
            "MFA disabled",
            user_id=challenge.user_id,
            challenge_type=challenge.challenge_type,
        )

    async def _continue_refresh_after_mfa(self, challenge: Challenge) -> AuthTokens:
        token_id = (challenge.payload or {}).get("refresh_token_id")
        if not isinstance(token_id, str):
            raise InvalidChallengeToken()
        try:
            refresh_token_id = UUID(token_id)
        except ValueError as exc:
            raise InvalidChallengeToken() from exc

        user = await self._get_session_user(challenge.user_id)
        tokens = await self._complete_refresh(user, refresh_token_id)
        await self.challenge_service.finish_challenge(challenge_selector=challenge.selector)
        return tokens

    async def register(self, username: str, password: SecretStr, email: EmailStr) -> User:
        user = await self.user_service.create_user(LocalUserRegistration(username, email, password))
        token = await self.challenge_service.start_challenge(
            challenge_type=ChallengeType.EMAIL_VERIFICATION,
            user_id=user.id,
        )
        await self.email_notification.send_verification_email(to=email, token=token)

        return user

    async def login(self, email: EmailStr, password: SecretStr) -> AuthResult:
        self.logger.info("Start logging")
        user = await self.user_service.authenticate(email=email, password=password)

        if user.mfa_enabled:
            challenge_token = await self.challenge_service.start_challenge(
                challenge_type=ChallengeType.LOGIN,
                user_id=user.id,
            )
            return MFAVerificationRequired(challenge_token=challenge_token)

        return await self._complete_login(user_id=user.id)

    async def logout(self, refresh_token: str) -> None:
        await self.token_service.revoke_refresh_session(raw_token=refresh_token)

    async def refresh_tokens(self, refresh_token: str) -> AuthResult:
        token = await self.token_service.resolve_refresh_token(raw_token=refresh_token)
        user = await self._get_session_user(token.user_id)
        await self.rate_limiter.check_refresh_family(token.family_id)

        if user.mfa_enabled:
            challenge_token = await self.challenge_service.start_challenge(
                challenge_type=ChallengeType.REFRESH,
                user_id=user.id,
                payload={"refresh_token_id": str(token.id)},
            )
            return MFAVerificationRequired(challenge_token=challenge_token)

        return await self._complete_refresh(user, token.id)

    async def change_password(self, user_id: UUID, old_password: SecretStr, new_password: SecretStr) -> AuthTokens:
        user = await self.user_service.change_password(
            user_id=user_id,
            old_password=old_password,
            new_password=new_password,
        )
        await self.challenge_service.consume_all_for_user(user_id=user.id)
        await self.token_service.revoke_all_tokens_for_user(user_id=user.id)

        return await self.token_service.issue_tokens(user_id=user.id, is_admin=user.is_admin)

    async def initiate_password_reset(self, email: str) -> None:
        try:
            await self.rate_limiter.check_reset_email(email)
        except RateLimitExceeded:
            # Keep the public response identical for known and unknown addresses.
            return

        if not (user := await self.user_service.find_user_by_email(email=email)):
            self.logger.warning("User not found for password reset", email=email)
            return
        if user.hashed_password is None:
            return

        challenge_token = await self.challenge_service.start_challenge(
            challenge_type=ChallengeType.PASSWORD_RESET,
            user_id=user.id,
        )

        try:
            await self.email_notification.send_refresh_password_email(to=email, token=challenge_token)
        except (SMTPException, OSError) as exc:
            self.logger.warning("Password reset email delivery failed", user_id=user.id, error_type=type(exc).__name__)
            raise PasswordResetDeliveryFailed from exc

    async def reset_password(self, token: str, new_password: SecretStr) -> None:
        challenge = await self.challenge_service.get_challenge(
            challenge_token=token, expected_type=ChallengeType.PASSWORD_RESET
        )
        await self.rate_limiter.check_reset_challenge(challenge.id, challenge.expires_at)

        user = await self.user_service.get_user(challenge.user_id)
        if user.hashed_password is None:
            raise InvalidChallengeToken()
        await self.user_service.set_password(user_id=challenge.user_id, new_password=new_password)
        await self.challenge_service.finish_challenge(challenge_selector=challenge.selector)
        await self.challenge_service.consume_all_for_user(user_id=challenge.user_id)
        await self.token_service.revoke_all_tokens_for_user(user_id=challenge.user_id)

    async def confirm_email(self, token: str) -> None:
        challenge = await self.challenge_service.get_challenge(
            challenge_token=token, expected_type=ChallengeType.EMAIL_VERIFICATION
        )

        await self.user_service.confirm_email(user_id=challenge.user_id, email_confirmed=True)

        await self.challenge_service.finish_challenge(challenge_selector=challenge.selector)

    async def enable_mfa(self, user: User) -> MFAEnableRequired:
        uri = await self.mfa_service.setup(user_id=user.id, email=user.email)
        token = await self.challenge_service.start_challenge(
            user_id=user.id,
            challenge_type=ChallengeType.MFA_ENABLE,
        )

        return MFAEnableRequired(
            uri=uri,
            challenge_token=token,
        )

    async def disable_mfa(self, user: User) -> MFAVerificationRequired:
        factor_id = await self.mfa_service.get_enabled_factor_id(user_id=user.id)
        token = await self.challenge_service.start_challenge(
            user_id=user.id,
            challenge_type=ChallengeType.MFA_DISABLE,
            payload={"factor_id": str(factor_id)},
        )

        return MFAVerificationRequired(challenge_token=token)

    async def verify_mfa_challenge(self, code: str, challenge_token: str) -> AuthTokens | None:
        challenge = await self.challenge_service.get_challenge(
            challenge_token=challenge_token, expected_type=self._continue_fn_map.keys()
        )
        self.logger.info("Start verify token", challenge_type=challenge.challenge_type)

        challenge_type = ChallengeType(challenge.challenge_type)
        factor_id = None
        if challenge_type == ChallengeType.MFA_DISABLE:
            factor_id = (challenge.payload or {}).get("factor_id")
            if not isinstance(factor_id, str):
                raise InvalidChallengeToken()

        await self.rate_limiter.check_mfa_challenge(challenge.id, challenge.user_id, challenge.expires_at)
        if not await self.mfa_service.verify(user_id=challenge.user_id, code=code, enabled_factor_id=factor_id):
            self.logger.warning("Invalid MFA code", user_id=challenge.user_id)
            raise InvalidMFACode()

        resume_func = self._continue_fn_map[challenge_type]
        return await resume_func(challenge=challenge)
