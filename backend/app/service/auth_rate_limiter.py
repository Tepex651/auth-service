from asyncio import timeout
from datetime import UTC, datetime
from hmac import digest
from math import ceil
from typing import NamedTuple
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.exceptions.rate_limit import RateLimitExceeded, RateLimitUnavailable
from app.settings import AuthRateLimitSettings

_CONSUME = """
local retry_after = 0
local counts = {}
for i, key in ipairs(KEYS) do
    local count = redis.call('GET', key)
    counts[i] = count
    if count and tonumber(count) >= tonumber(ARGV[2 * i - 1]) then
        retry_after = math.max(retry_after, redis.call('TTL', key), 1)
    end
end
if retry_after > 0 then
    return retry_after
end
for i, key in ipairs(KEYS) do
    if counts[i] then
        redis.call('INCR', key)
    else
        redis.call('SET', key, 1, 'EX', ARGV[2 * i])
    end
end
return 0
"""


class _Budget(NamedTuple):
    scope: str
    identity: str
    attempts: int
    window_seconds: int


def _remaining_seconds(expires_at: datetime) -> int:
    return max(1, ceil((expires_at - datetime.now(UTC)).total_seconds()))


class AuthRateLimiter:
    def __init__(self, redis: Redis, settings: AuthRateLimitSettings, secret: str) -> None:
        self._redis = redis
        self._settings = settings
        self._key = digest(secret.encode(), b"auth-rate-limit:v1", "sha256")

    async def check_login(self, ip: str, login: str, *, provider_id: str | None = None) -> None:
        settings = self._settings
        identifier = f"{provider_id}:{login}" if provider_id is not None else login
        await self._consume(
            _Budget(
                "login:ip-email",
                f"{ip}/{identifier.casefold()}",
                settings.login_ip_email_attempts,
                settings.login_ip_email_window_seconds,
            ),
        )

    async def check_mfa_challenge(self, challenge_id: UUID, user_id: UUID, expires_at: datetime) -> None:
        settings = self._settings
        await self._consume(
            _Budget(
                "mfa:challenge", str(challenge_id), settings.mfa_challenge_attempts, _remaining_seconds(expires_at)
            ),
            _Budget("mfa:account", str(user_id), settings.mfa_account_attempts, settings.mfa_account_window_seconds),
        )

    async def check_refresh_family(self, family_id: UUID) -> None:
        settings = self._settings
        await self._consume(
            _Budget(
                "refresh:family",
                str(family_id),
                settings.refresh_family_attempts,
                settings.refresh_family_window_seconds,
            ),
        )

    async def check_reset_email(self, email: str) -> None:
        settings = self._settings
        await self._consume(
            _Budget(
                "reset:email", email.casefold(), settings.reset_email_attempts, settings.reset_email_window_seconds
            ),
        )

    async def check_reset_challenge(self, challenge_id: UUID, expires_at: datetime) -> None:
        await self._consume(
            _Budget(
                "reset:challenge",
                str(challenge_id),
                self._settings.reset_challenge_attempts,
                _remaining_seconds(expires_at),
            ),
        )

    async def _consume(self, *budgets: _Budget) -> None:
        keys = []
        args = []
        for budget in budgets:
            identity = digest(self._key, budget.identity.encode(), "sha256").hex()
            keys.append(f"auth-rate-limit:v1:{budget.scope}:{identity}")
            args.extend((budget.attempts, budget.window_seconds))

        try:
            async with timeout(0.25):
                retry_after: int = await self._redis.eval(_CONSUME, len(keys), *keys, *args)
        except (RedisError, TimeoutError) as exc:
            raise RateLimitUnavailable() from exc
        if retry_after:
            raise RateLimitExceeded(retry_after)
