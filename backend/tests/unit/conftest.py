from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.security.hasher import AsyncSecureHasher
from app.security.stateful_token import StatefulTokenCodec

TEST_BCRYPT_COST = 4


@pytest.fixture(scope="session")
def hasher():
    from app.security.hasher import SecureHasher

    hasher = SecureHasher(bcrypt_cost=TEST_BCRYPT_COST)
    return hasher


@pytest.fixture
def stateful_token_repository():
    return SimpleNamespace(get_by_selector=AsyncMock())


@pytest.fixture
async def async_hasher():
    async with AsyncSecureHasher.create(bcrypt_cost=TEST_BCRYPT_COST, concurrency=2) as hasher:
        yield hasher


@pytest.fixture
def codec(async_hasher, stateful_token_repository):
    return StatefulTokenCodec(hasher=async_hasher, repository=stateful_token_repository)
