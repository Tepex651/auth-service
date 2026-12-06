from collections.abc import Set
from datetime import UTC, datetime, timedelta
from uuid import UUID

import structlog

from app.containers.enums import ChallengeType
from app.db.models.challenge import Challenge
from app.exceptions.challenge import (
    ChallengeAlreadyConsumed,
    ChallengeCreationFailed,
    ChallengeExpired,
    ChallengeNotFound,
    ChallengeNotFoundOrConsumed,
    InvalidChallengeToken,
    UnsupportedChallengeType,
)
from app.exceptions.token import TokenSelectorFormatInvalid, TokenValidatorFormatInvalid
from app.repository.challenge import ChallengeRepository
from app.security.hasher import AsyncSecureHasher
from app.security.stateful_token import StatefulTokenCodec


class ChallengeService:
    def __init__(
        self,
        repository: ChallengeRepository,
        hasher: AsyncSecureHasher,
        ttl_map: dict[ChallengeType, timedelta],
    ) -> None:
        self.repository = repository
        self.token_codec = StatefulTokenCodec(hasher=hasher, repository=repository)
        self._ttl_map = ttl_map

        self.logger = structlog.get_logger(__name__)

    async def start_challenge(self, challenge_type: ChallengeType, user_id: UUID, payload: dict | None = None) -> str:
        selector = self.token_codec.generate_selector()
        validator = self.token_codec.generate_validator()

        expires_at = datetime.now(UTC) + self._ttl_map[challenge_type]

        if not await self.repository.insert(
            selector=selector,
            validator_hash=await self.token_codec.hash_validator(validator),
            challenge_type=challenge_type,
            payload=payload,
            user_id=user_id,
            expires_at=expires_at,
        ):
            self.logger.warning("Failed to create challenge")
            raise ChallengeCreationFailed()

        self.logger.info(
            "MFA challenge created",
            challenge_type=challenge_type,
            user_id=user_id,
            selector=selector,
        )

        return f"{selector}.{validator}"

    async def finish_challenge(self, challenge_selector: str) -> None:
        if not await self.repository.update_consumed_at_now(challenge_selector=challenge_selector):
            self.logger.warning("Challenge not found or already consumed")
            raise ChallengeNotFoundOrConsumed()

    async def consume_all_for_user(self, user_id: UUID) -> None:
        await self.repository.consume_all_for_user(user_id=user_id)

    async def get_challenge(
        self, challenge_token: str, *, expected_type: ChallengeType | Set[ChallengeType]
    ) -> Challenge:
        self.logger.debug("Resolving challenge token")

        try:
            challenge, validator_ok = await self.token_codec.resolve(challenge_token)
        except TokenSelectorFormatInvalid as exc:
            raise ChallengeNotFound() from exc
        except TokenValidatorFormatInvalid as exc:
            raise InvalidChallengeToken() from exc

        if not challenge:
            self.logger.warning("Challenge not found")
            raise ChallengeNotFound()

        if not validator_ok:
            self.logger.warning("Invalid challenge token")
            raise InvalidChallengeToken()

        if challenge.consumed_at is not None:
            self.logger.warning("Challenge already consumed")
            raise ChallengeAlreadyConsumed()

        if challenge.expires_at < datetime.now(UTC):
            self.logger.warning("Challenge expired")
            raise ChallengeExpired()

        allowed_types = {expected_type} if isinstance(expected_type, ChallengeType) else expected_type
        if challenge.challenge_type not in allowed_types:
            raise UnsupportedChallengeType("Unsupported challenge type")

        return challenge
