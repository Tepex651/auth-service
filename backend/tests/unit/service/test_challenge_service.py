from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.api.dependencies.service import get_challenge_service
from app.containers.enums import ChallengeType
from app.repository.challenge import ChallengeRepository
from app.settings import Settings, TokenSettings
from tests.settings import load_test_settings
from tests.unit.conftest import TEST_BCRYPT_COST


@pytest.mark.parametrize(
    ("challenge_type", "ttl_seconds"),
    [
        (ChallengeType.EMAIL_VERIFICATION, 3600),
        (ChallengeType.MFA_ENABLE, 600),
        (ChallengeType.MFA_DISABLE, 90),
        (ChallengeType.LOGIN, 90),
        (ChallengeType.REFRESH, 90),
    ],
)
async def test_challenge_uses_ttl_for_its_purpose(monkeypatch, mocker, challenge_type, ttl_seconds):
    monkeypatch.setenv("EMAIL_VERIFICATION_TTL", "PT1H")
    monkeypatch.setenv("MFA_SETUP_TTL", "PT10M")
    monkeypatch.setenv("MFA_CHALLENGE_TTL", "PT90S")
    settings = mocker.Mock(
        spec=Settings,
        app=SimpleNamespace(bcrypt_cost=TEST_BCRYPT_COST),
        token=load_test_settings(TokenSettings, secret_key="test-only-secret-key-for-challenge-ttl"),
    )
    repository_insert = mocker.patch.object(ChallengeRepository, "insert")
    now = datetime.now(UTC)
    mocker.patch("app.service.challenge_service.datetime").now.return_value = now
    service = get_challenge_service(settings, mocker.Mock())

    await service.start_challenge(challenge_type, uuid4())

    assert repository_insert.await_args.kwargs["expires_at"] == now + timedelta(seconds=ttl_seconds)
