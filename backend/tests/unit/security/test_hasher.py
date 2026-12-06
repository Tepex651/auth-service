from asyncio import CancelledError, create_task, get_running_loop, wait_for
from threading import Event

import pytest
from anyio import create_task_group, wait_all_tasks_blocked

from app.security.hasher import AsyncSecureHasher, SecureHasher


async def test_reservation_hash_and_verify_share_capacity():
    async with AsyncSecureHasher.create(bcrypt_cost=4, concurrency=1) as hasher:
        async with create_task_group() as tasks:
            async with hasher.reserve():
                tasks.start_soon(hasher.hash, "another-password")
                tasks.start_soon(hasher.verify, "another-password", hasher.dummy_hash)
                await wait_all_tasks_blocked()

                stats = hasher.capacity_statistics()
                assert (stats.borrowed_tokens, stats.tasks_waiting) == (1, 2)
                hashed = await hasher.hash("test-password")
                assert await hasher.verify("test-password", hashed)
                assert hasher.capacity_statistics().tasks_waiting == 2

        assert hasher.capacity_statistics().borrowed_tokens == 0


async def test_cancelled_hash_keeps_slot_until_worker_exits(monkeypatch):
    loop = get_running_loop()
    started = loop.create_future()
    release = Event()
    hash_password = SecureHasher.hash

    def hold_bcrypt_worker(hasher, secret):
        loop.call_soon_threadsafe(started.set_result, None)
        if not release.wait(timeout=5):
            raise TimeoutError("Test did not release bcrypt worker")
        return hash_password(hasher, secret)

    async with AsyncSecureHasher.create(bcrypt_cost=4, concurrency=1) as hasher:
        monkeypatch.setattr(SecureHasher, "hash", hold_bcrypt_worker)
        worker = create_task(hasher.hash("test-password"))
        try:
            await wait_for(started, timeout=2)
            worker.cancel()
            async with create_task_group() as tasks:
                tasks.start_soon(hasher.verify, "test-password", hasher.dummy_hash)
                try:
                    await wait_all_tasks_blocked()
                    stats = hasher.capacity_statistics()
                    assert (stats.borrowed_tokens, stats.tasks_waiting) == (1, 1)
                finally:
                    release.set()
        finally:
            release.set()

        with pytest.raises(CancelledError):
            await worker
        assert hasher.capacity_statistics().borrowed_tokens == 0


def test_hash_returns_valid_bcrypt_format(hasher):
    secret = "my-secret-password"
    hashed = hasher.hash(secret)
    assert hashed.startswith("$2b$04$")
    assert len(hashed) == 60


def test_hash_generates_different_hashes_for_same_input(hasher):
    secret = "my-secret-password"

    hash_1 = hasher.hash(secret)
    hash_2 = hasher.hash(secret)

    assert hash_1 != hash_2


def test_roundtrip_correct_password(hasher):
    secret = "my-secret-password"
    hashed = hasher.hash(secret)

    assert hasher.verify(secret, hashed)


def test_verify_wrong_password_returns_false(hasher):
    secret = "my-secret-password"
    wrong_secret = "wrong-password"
    hashed = hasher.hash(secret)
    assert not hasher.verify(wrong_secret, hashed)


def test_roundtrip_empty_string(hasher):
    secret = ""
    hashed = hasher.hash(secret)
    assert hasher.verify(secret, hashed)


def test_roundtrip_special_characters(hasher):
    secret = "p@$$w0rd!#%&"
    hashed = hasher.hash(secret)
    assert hasher.verify(secret, hashed)


@pytest.mark.parametrize("invalid_input", [None, 123, 45.6, [], {}, b"bytes"])
def test_hash_raises_on_invalid_input(hasher, invalid_input):
    with pytest.raises(AttributeError):
        hasher.hash(invalid_input)


@pytest.mark.parametrize("invalid_input", [None, 123, 45.6, [], {}, b"bytes"])
def test_verify_raises_on_invalid_input(hasher, invalid_input):
    secret = "my-secret-password"
    hashed = hasher.hash(secret)

    with pytest.raises(AttributeError):
        hasher.verify(invalid_input, hashed)


@pytest.mark.parametrize("secret", ["a" * 72, "я" * 36, "🔑" * 18])
def test_password_at_72_byte_limit_round_trips(hasher, secret):
    assert len(secret.encode("utf-8")) == 72

    hashed = hasher.hash(secret)

    assert hasher.verify(secret, hashed) is True
    assert hasher.verify(secret[:-1], hashed) is False


@pytest.mark.parametrize("secret", ["a" * 73, "я" * 36 + "a", "🔑" * 18 + "a"])
def test_hash_rejects_password_over_72_bytes(hasher, secret):
    with pytest.raises(ValueError):
        hasher.hash(secret)


@pytest.mark.parametrize("secret", ["a" * 73, "я" * 36 + "a", "🔑" * 18 + "a"])
def test_verify_rejects_password_over_72_bytes_instead_of_truncating(hasher, secret):
    prefix = secret[:-1]
    hashed = hasher.hash(prefix)

    with pytest.raises(ValueError):
        hasher.verify(secret, hashed)


@pytest.mark.parametrize("hashed", ["", "not-a-bcrypt-hash", "$2b$04$truncated"])
def test_verify_rejects_malformed_hash(hasher, hashed):
    with pytest.raises(ValueError):
        hasher.verify("password", hashed)
