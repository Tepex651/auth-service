from types import SimpleNamespace

import pytest

from app.exceptions.token import TokenFormatInvalid


def test_generate_selector_length(codec):
    selector = codec.generate_selector()

    assert isinstance(selector, str)
    assert len(selector) == 22


def test_generate_validator_length(codec):
    validator = codec.generate_validator()

    assert isinstance(validator, str)
    assert len(validator) == 43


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
async def test_resolve_existing_record_checks_validator(codec, stateful_token_repository, mocker, matches):
    selector = codec.generate_selector()
    validator = codec.generate_validator()
    stored_validator = validator if matches else codec.generate_validator()
    record = SimpleNamespace(validator_hash=codec.hash_validator(stored_validator))
    stateful_token_repository.get_by_selector.return_value = record
    verify = mocker.spy(codec.hasher, "verify")

    resolved, validator_ok = await codec.resolve(codec.encode(selector, validator))

    assert resolved is record
    assert validator_ok is matches
    stateful_token_repository.get_by_selector.assert_awaited_once_with(selector)
    verify.assert_called_once_with(validator, record.validator_hash)


async def test_resolve_missing_record_still_verifies_against_dummy_hash(codec, stateful_token_repository, mocker):
    selector = codec.generate_selector()
    validator = codec.generate_validator()
    stateful_token_repository.get_by_selector.return_value = None
    verify = mocker.spy(codec.hasher, "verify")

    resolved, validator_ok = await codec.resolve(codec.encode(selector, validator))

    assert resolved is None
    assert validator_ok is False
    stateful_token_repository.get_by_selector.assert_awaited_once_with(selector)
    verify.assert_called_once()
    supplied_validator, dummy_hash = verify.call_args.args
    assert supplied_validator == validator
    assert codec.hasher.verify("_dummy_", dummy_hash) is True


@pytest.mark.parametrize(
    "raw_token",
    [
        "",
        "no-dot",
        "too.many.dots",
        ".",
        ".validator",
        "selector.",
        f"{'a' * 21}.{'b' * 44}",
        f"{'a' * 22}.{'b' * 4096}",
        f"{'a' * 21}+.{'b' * 43}",
        f"{'a' * 22}.{'b' * 42}é",
    ],
)
async def test_resolve_invalid_format_does_not_fetch_or_hash(codec, stateful_token_repository, mocker, raw_token):
    hash_validator = mocker.spy(codec, "hash_validator")
    verify = mocker.spy(codec.hasher, "verify")

    with pytest.raises(TokenFormatInvalid):
        await codec.resolve(raw_token)

    stateful_token_repository.get_by_selector.assert_not_awaited()
    hash_validator.assert_not_called()
    verify.assert_not_called()


async def test_resolve_propagates_lookup_failure(codec, stateful_token_repository, mocker):
    error = RuntimeError("Token lookup unavailable")
    stateful_token_repository.get_by_selector.side_effect = error
    verify = mocker.spy(codec.hasher, "verify")

    raw_token = codec.encode(codec.generate_selector(), codec.generate_validator())
    with pytest.raises(RuntimeError) as exc_info:
        await codec.resolve(raw_token)

    assert exc_info.value is error
    stateful_token_repository.get_by_selector.assert_awaited_once()
    verify.assert_not_called()
