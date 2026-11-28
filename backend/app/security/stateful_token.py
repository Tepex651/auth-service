import secrets
from collections.abc import Awaitable, Callable

from app.exceptions.token import TokenFormatInvalid

from .hasher import SecureHasher


class StatefulTokenCodec:
    def __init__(self, hasher: SecureHasher):
        self.hasher = hasher

    def generate_selector(self) -> str:
        return secrets.token_urlsafe(16)

    def generate_validator(self) -> str:
        return secrets.token_urlsafe(32)

    def encode(self, selector: str, validator: str) -> str:
        return f"{selector}.{validator}"

    def split(self, raw: str) -> tuple[str, str]:
        if raw.count(".") != 1:
            raise TokenFormatInvalid("Token must contain exactly one '.' separator")

        selector, validator = raw.split(".", 1)

        return selector, validator

    def hash_validator(self, validator: str) -> str:
        return self.hasher.hash(validator)

    def verify_validator(self, validator: str, hashed: str) -> bool:
        return self.hasher.verify(validator, hashed)

    async def resolve[Record](
        self,
        raw_token: str,
        fetch_by_selector: Callable[[str], Awaitable[Record | None]],
        get_hash_from_record: Callable[[Record], str],
    ) -> tuple[Record | None, bool]:
        """Timing-safe token resolution.

        Always runs bcrypt compare — even if the record is not found — to prevent
        timing-based selector enumeration attacks.

        Returns ``(record, validator_ok)``. The caller should check
        ``record is None`` and ``not validator_ok`` separately.
        """
        selector, validator = self.split(raw_token)

        record = await fetch_by_selector(selector)

        hash_to_verify = get_hash_from_record(record) if record else self.hash_validator("_dummy_")
        validator_ok = self.verify_validator(validator, hash_to_verify)

        return record, validator_ok
