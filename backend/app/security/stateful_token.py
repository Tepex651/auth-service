import re
import secrets
from typing import Protocol

from app.exceptions.token import TokenFormatInvalid, TokenSelectorFormatInvalid, TokenValidatorFormatInvalid

from .hasher import SecureHasher

_SELECTOR_PATTERN = r"[A-Za-z0-9_-]{22}"
_VALIDATOR_PATTERN = r"[A-Za-z0-9_-]{43}"
SELECTOR_VALIDATOR_PATTERN = rf"^{_SELECTOR_PATTERN}\.{_VALIDATOR_PATTERN}$"
_selector_pattern = re.compile(_SELECTOR_PATTERN)
_validator_pattern = re.compile(_VALIDATOR_PATTERN)


class _TokenRecord(Protocol):
    @property
    def validator_hash(self) -> str: ...


class _TokenRepository[Record: _TokenRecord](Protocol):
    async def get_by_selector(self, selector: str) -> Record | None: ...


class StatefulTokenCodec[Record: _TokenRecord]:
    def __init__(self, hasher: SecureHasher, repository: _TokenRepository[Record]):
        self.hasher = hasher
        self._repository = repository

    def generate_selector(self) -> str:
        return secrets.token_urlsafe(16)

    def generate_validator(self) -> str:
        return secrets.token_urlsafe(32)

    def encode(self, selector: str, validator: str) -> str:
        return f"{selector}.{validator}"

    def split(self, raw: str) -> tuple[str, str]:
        separator = raw.find(".")
        if separator == -1 or raw.find(".", separator + 1) != -1:
            raise TokenFormatInvalid("Token must contain exactly one '.' separator")

        if not _selector_pattern.fullmatch(raw, 0, separator):
            raise TokenSelectorFormatInvalid()
        if not _validator_pattern.fullmatch(raw, separator + 1):
            raise TokenValidatorFormatInvalid()

        return raw[:separator], raw[separator + 1 :]

    def hash_validator(self, validator: str) -> str:
        return self.hasher.hash(validator)

    def verify_validator(self, validator: str, hashed: str) -> bool:
        return self.hasher.verify(validator, hashed)

    async def resolve(self, raw_token: str) -> tuple[Record | None, bool]:
        """Find a record by selector and verify the token's validator.

        For a well-formed token, run a bcrypt comparison even when no record exists.
        """
        selector, validator = self.split(raw_token)

        record = await self._repository.get_by_selector(selector)

        hash_to_verify = record.validator_hash if record is not None else self.hash_validator("_dummy_")
        validator_ok = self.verify_validator(validator, hash_to_verify)

        return record, validator_ok
