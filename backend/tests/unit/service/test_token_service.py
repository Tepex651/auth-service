from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from structlog.testing import capture_logs

from app.db.models.token import Token
from app.exceptions.token import TokenExpired, TokenValidatorMismatch
from app.repository.token import TokenRepository
from app.service.token_service import TokenService


TEST_ACCESS_TOKEN_TTL = timedelta(minutes=15)
TEST_REFRESH_TOKEN_TTL = timedelta(hours=1)
TEST_SECRET_KEY = "TEST-SECRET-KEY"


@pytest.fixture
def token_repository(mocker):
    return mocker.AsyncMock(spec=TokenRepository)


@pytest.fixture
def token_service(token_repository, async_hasher) -> TokenService:
    return TokenService(
        token_repository=token_repository,
        hasher=async_hasher,
        secret_key=TEST_SECRET_KEY,
        jwt_algorithm="HS256",
        refresh_token_ttl=TEST_REFRESH_TOKEN_TTL,
        access_token_ttl=TEST_ACCESS_TOKEN_TTL,
    )


# TEST ACCESS TOKENS
def test_issue_access_token_and_verify(token_service: TokenService):
    user_id = uuid4()
    is_admin = False
    token = token_service.issue_access_token(user_id=user_id, is_admin=is_admin)
    assert token.value is not None
    assert token.expires_in == TEST_ACCESS_TOKEN_TTL.seconds

    token_data = token_service.verify_access_token(token=token.value)
    assert token_data["sub"] == str(user_id)
    assert token_data["is_admin"] == is_admin


def test_expired_access_token_is_rejected_without_logging_it(token_service: TokenService):
    token_service.access_token_ttl = timedelta(seconds=-1)
    token = token_service.issue_access_token(user_id=uuid4(), is_admin=False)

    with capture_logs() as logs, pytest.raises(TokenExpired):
        token_service.verify_access_token(token=token.value)

    assert logs == [{"event": "Access token expired", "log_level": "warning"}]


def test_wrong_signature_is_rejected_without_logging_access_token(token_service: TokenService):
    header, payload, signature = token_service.issue_access_token(user_id=uuid4(), is_admin=False).value.split(".")
    changed_character = "A" if signature[0] != "A" else "B"
    token = f"{header}.{payload}.{changed_character}{signature[1:]}"

    with capture_logs() as logs, pytest.raises(TokenValidatorMismatch):
        token_service.verify_access_token(token=token)

    assert logs == [{"event": "Access token validation failed", "log_level": "warning"}]


@pytest.mark.parametrize(
    "token",
    ["abc.def", "abc..def", "abc.def.ghi.jkl", "ab+.def.ghi", "a.def.ghi", f"{'a' * 4092}.ab.cd"],
)
def test_malformed_access_token_is_rejected_before_decoding(token_service: TokenService, mocker, token):
    decode = mocker.patch("app.service.token_service.jwt.decode")

    with pytest.raises(TokenValidatorMismatch):
        token_service.verify_access_token(token=token)

    decode.assert_not_called()


# TEST REFRESH TOKENS
async def test_issue_refresh_token_and_resolve(token_service: TokenService, token_repository, mocker):
    user_id = uuid4()
    raw_token = await token_service.issue_refresh_token(user_id=user_id)
    assert raw_token.value is not None
    assert "." in raw_token.value

    selector, _ = token_service.token_codec.split(raw_token.value)
    token_repository.get_by_selector.return_value = Token(
        selector=selector, expires_at=datetime.now(UTC) + token_service.refresh_token_ttl, user_id=user_id
    )
    mocker.patch.object(token_service.token_codec.hasher, "verify", return_value=True)
    with capture_logs() as logs:
        token = await token_service.resolve_refresh_token(raw_token=raw_token.value)

    assert token.user_id == user_id
    assert token_repository.get_by_selector.await_args_list == [mocker.call(selector), mocker.call(selector)]
    assert logs == [{"event": "Token resolved successfully", "log_level": "info"}]


async def test_resolve_refresh_token_and_verify_expired(token_service: TokenService, token_repository):
    user_id = uuid4()
    token_repository.insert.return_value = True
    raw_token = await token_service.issue_refresh_token(user_id=user_id)

    selector, validator = token_service.token_codec.split(raw_token.value)
    validator_hash = await token_service.token_codec.hash_validator(validator)

    token = Token(
        selector=selector,
        expires_at=datetime.now(UTC) - token_service.refresh_token_ttl,
        validator_hash=validator_hash,
    )
    token_repository.get_by_selector.return_value = token
    with capture_logs() as logs, pytest.raises(TokenExpired):
        await token_service.resolve_refresh_token(raw_token=raw_token.value)

    assert logs == [{"event": "Token expired", "expires_at": token.expires_at, "log_level": "warning"}]
