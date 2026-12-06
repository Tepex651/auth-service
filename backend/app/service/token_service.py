import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt
import structlog

from app.containers.auth import AuthTokens, GeneratedToken
from app.db.models.token import Token
from app.exceptions.auth import InvalidRefreshToken, RefreshTokenReuseDetected
from app.exceptions.token import TokenCreationFailed, TokenExpired, TokenNotFound, TokenRevoked, TokenValidatorMismatch
from app.logger import logger
from app.repository.token import TokenRepository
from app.security.hasher import AsyncSecureHasher
from app.security.stateful_token import StatefulTokenCodec

_MAX_ACCESS_TOKEN_LENGTH = 4096
_jwt_segment_pattern = re.compile(r"[A-Za-z0-9_-]+")


def utcnow() -> datetime:
    return datetime.now(UTC)


class TokenService:
    def __init__(
        self,
        secret_key: str,
        jwt_algorithm: str,
        refresh_token_ttl: timedelta,
        access_token_ttl: timedelta,
        token_repository: TokenRepository,
        hasher: AsyncSecureHasher,
    ) -> None:
        self.secret_key = secret_key

        self.refresh_token_ttl = refresh_token_ttl
        self.access_token_ttl = access_token_ttl

        self.jwt_algorithm = jwt_algorithm
        self.token_repository = token_repository
        self.token_codec = StatefulTokenCodec(hasher=hasher, repository=token_repository)

        self.logger = structlog.get_logger()

    async def issue_refresh_token(
        self,
        *,
        user_id: UUID,
        family_id: UUID | None = None,
    ) -> GeneratedToken:
        """Persist a refresh token and return its raw selector and validator."""
        selector = self.token_codec.generate_selector()
        validator = self.token_codec.generate_validator()
        now = utcnow()
        expires_in = int(self.refresh_token_ttl.total_seconds())
        expires_at = now + timedelta(seconds=expires_in)

        if not await self.token_repository.insert(
            selector=selector,
            validator_hash=await self.token_codec.hash_validator(validator),
            user_id=user_id,
            expires_at=expires_at,
            family_id=family_id if family_id is not None else uuid4(),
        ):
            self.logger.warning("Can't create token")
            raise TokenCreationFailed()

        return GeneratedToken(f"{selector}.{validator}", expires_in)

    async def _authenticate_refresh_token(
        self,
        *,
        raw_token: str,
    ) -> Token:
        token, validator_ok = await self.token_codec.resolve(raw_token)
        extra = {"selector": raw_token.split(".", 1)[0]}

        if not token:
            self.logger.warning("Token not found", **extra)
            raise TokenNotFound()

        if not validator_ok:
            self.logger.warning("Token validation missmatch", **extra)
            raise TokenValidatorMismatch()

        await self.token_repository.lock_for_user(token.user_id)
        # Rotation or revocation may have committed while this request waited.
        current = await self.token_repository.get_by_selector(extra["selector"])
        if current is None:
            raise TokenNotFound()
        return current

    def _check_refresh_token_active(self, token: Token) -> None:
        extra = {"selector": token.selector}
        if token.revoked:
            self.logger.warning("Token revoked", **extra)
            raise TokenRevoked()

        if token.expires_at <= utcnow():
            self.logger.warning("Token expired", **extra, expires_at=token.expires_at)
            raise TokenExpired()

        logger.info("Token resolved successfully", **extra)

    # ---------- ACCESS TOKEN ----------

    def issue_access_token(
        self,
        *,
        user_id: UUID,
        is_admin: bool,
    ) -> GeneratedToken:
        """
        Issue JWT access token and return (token, expires_in_seconds)
        """
        now = utcnow()
        expires_in = int(self.access_token_ttl.total_seconds())
        expires_at = now + timedelta(seconds=expires_in)

        payload = {
            "sub": str(user_id),
            "is_admin": is_admin,
            "iat": int(now.timestamp()),
            "exp": int(expires_at.timestamp()),
            "aud": "iam",
            "iss": "iam",
        }

        token = jwt.encode(
            payload,
            self.secret_key,
            algorithm=self.jwt_algorithm,
        )

        return GeneratedToken(token, expires_in)

    def verify_access_token(self, token: str) -> dict[str, Any]:
        """
        Verify and decode access token.
        Raises if invalid / expired.
        """
        if len(token) > _MAX_ACCESS_TOKEN_LENGTH:
            raise TokenValidatorMismatch()

        segments = token.split(".")
        if len(segments) != 3 or any(
            not _jwt_segment_pattern.fullmatch(segment) or len(segment) % 4 == 1 for segment in segments
        ):
            raise TokenValidatorMismatch()

        try:
            return jwt.decode(
                token,
                self.secret_key,
                algorithms=[self.jwt_algorithm],
                audience="iam",
                issuer="iam",
            )
        except jwt.ExpiredSignatureError as exc:
            self.logger.warning("Access token expired")
            raise TokenExpired() from exc
        except jwt.InvalidTokenError as exc:
            self.logger.warning("Access token validation failed")
            raise TokenValidatorMismatch() from exc

    # ---------- REFRESH TOKEN ----------

    async def resolve_refresh_token(self, *, raw_token: str) -> Token:
        token = await self._authenticate_refresh_token(raw_token=raw_token)
        if token.rotated:
            await self.token_repository.revoke_family(family_id=token.family_id, user_id=token.user_id)
            self.logger.warning("Refresh token reuse detected", user_id=token.user_id, family_id=token.family_id)
            raise RefreshTokenReuseDetected()
        self._check_refresh_token_active(token)
        return token

    async def revoke_refresh_session(self, *, raw_token: str) -> None:
        token = await self._authenticate_refresh_token(raw_token=raw_token)
        if not token.rotated:
            self._check_refresh_token_active(token)
        await self.token_repository.revoke_family(family_id=token.family_id, user_id=token.user_id)

    # ---------- PUBLIC FLOWS ----------

    async def issue_tokens(self, user_id: UUID, is_admin: bool, *, family_id: UUID | None = None) -> AuthTokens:
        access_token = self.issue_access_token(
            user_id=user_id,
            is_admin=is_admin,
        )

        refresh_token = await self.issue_refresh_token(user_id=user_id, family_id=family_id)

        return AuthTokens(
            access_token=access_token,
            refresh_token=refresh_token,
        )

    async def rotate_tokens(self, *, refresh_token_id: UUID, user_id: UUID, is_admin: bool) -> AuthTokens:
        await self.token_repository.lock_for_user(user_id)
        family_id = await self.token_repository.rotate_active_by_id(token_id=refresh_token_id, user_id=user_id)
        if family_id is None:
            raise InvalidRefreshToken()

        return await self.issue_tokens(user_id=user_id, is_admin=is_admin, family_id=family_id)

    async def revoke_all_tokens_for_user(self, user_id: UUID) -> None:
        """
        Revoke all refresh tokens for user (logout-all).
        """
        await self.token_repository.revoke_by_user_id(user_id=user_id)
