from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.exceptions.token import TokenFormatInvalid


def test_generate_selector_length(codec):
    selector = codec.generate_selector()

    assert isinstance(selector, str)
    assert 21 <= len(selector) <= 24


def test_generate_validator_length(codec):
    validator = codec.generate_validator()

    assert isinstance(validator, str)
    assert 42 <= len(validator) <= 44


def test_round_trip_encode_and_split(codec):
    selector = codec.generate_selector()
    validator = codec.generate_validator()
    token = codec.encode(selector, validator)
    # check that the token has exactly one dot
    assert token.count(".") == 1

    split_selector, split_validator = codec.split(token)

    assert split_selector == selector
    assert split_validator == validator


@pytest.mark.parametrize("invalid_token", ["", "no-dot", "too.many.dots"])
def test_split_invalid_format_raises_exception(codec, invalid_token):
    with pytest.raises(TokenFormatInvalid):
        codec.split(invalid_token)


def test_hash_validator_calls_hasher(codec, mocker):
    validator = "test-validator"
    mock_hash = mocker.patch.object(codec.hasher, "hash", return_value="hashed-validator")

    hashed = codec.hash_validator(validator)

    mock_hash.assert_called_once_with(validator)
    assert hashed == "hashed-validator"


def test_verify_validator_delegates_to_hasher(codec, mocker):
    validator = "test-validator"
    hashed = "hashed-validator"
    mock_verify = mocker.patch.object(codec.hasher, "verify", return_value=True)

    result = codec.verify_validator(validator, hashed)

    mock_verify.assert_called_once_with(validator, hashed)
    assert result is True


@pytest.mark.parametrize("matches", [True, False])
async def test_resolve_existing_record_checks_validator(codec, mocker, matches):
    selector = codec.generate_selector()
    validator = codec.generate_validator()
    stored_validator = validator if matches else codec.generate_validator()
    record = SimpleNamespace(validator_hash=codec.hash_validator(stored_validator))
    fetch = AsyncMock(return_value=record)
    get_hash = Mock(side_effect=lambda item: item.validator_hash)
    verify = mocker.spy(codec.hasher, "verify")

    resolved, validator_ok = await codec.resolve(
        raw_token=codec.encode(selector, validator),
        fetch_by_selector=fetch,
        get_hash_from_record=get_hash,
    )

    assert resolved is record
    assert validator_ok is matches
    fetch.assert_awaited_once_with(selector)
    get_hash.assert_called_once_with(record)
    verify.assert_called_once_with(validator, record.validator_hash)


async def test_resolve_missing_record_still_verifies_against_dummy_hash(codec, mocker):
    selector = codec.generate_selector()
    validator = codec.generate_validator()
    fetch = AsyncMock(return_value=None)
    get_hash = Mock()
    verify = mocker.spy(codec.hasher, "verify")

    resolved, validator_ok = await codec.resolve(
        raw_token=codec.encode(selector, validator),
        fetch_by_selector=fetch,
        get_hash_from_record=get_hash,
    )

    assert resolved is None
    assert validator_ok is False
    fetch.assert_awaited_once_with(selector)
    get_hash.assert_not_called()
    verify.assert_called_once()
    supplied_validator, dummy_hash = verify.call_args.args
    assert supplied_validator == validator
    assert codec.hasher.verify("_dummy_", dummy_hash) is True


@pytest.mark.parametrize("raw_token", ["", "no-dot", "too.many.dots"])
async def test_resolve_invalid_format_does_not_fetch_or_hash(codec, mocker, raw_token):
    fetch = AsyncMock()
    get_hash = Mock()
    hash_validator = mocker.spy(codec, "hash_validator")
    verify = mocker.spy(codec.hasher, "verify")

    with pytest.raises(TokenFormatInvalid):
        await codec.resolve(
            raw_token=raw_token,
            fetch_by_selector=fetch,
            get_hash_from_record=get_hash,
        )

    fetch.assert_not_awaited()
    get_hash.assert_not_called()
    hash_validator.assert_not_called()
    verify.assert_not_called()


async def test_resolve_propagates_lookup_failure(codec, mocker):
    error = RuntimeError("Token lookup unavailable")
    fetch = AsyncMock(side_effect=error)
    get_hash = Mock()
    verify = mocker.spy(codec.hasher, "verify")

    with pytest.raises(RuntimeError) as exc_info:
        await codec.resolve(
            raw_token=codec.encode(codec.generate_selector(), codec.generate_validator()),
            fetch_by_selector=fetch,
            get_hash_from_record=get_hash,
        )

    assert exc_info.value is error
    fetch.assert_awaited_once()
    get_hash.assert_not_called()
    verify.assert_not_called()


@pytest.mark.xfail(strict=True, reason="StatefulTokenCodec.split currently accepts empty token components")
@pytest.mark.parametrize("raw_token", [".", ".validator", "selector."])
def test_split_rejects_empty_components(codec, raw_token):
    with pytest.raises(TokenFormatInvalid):
        codec.split(raw_token)
