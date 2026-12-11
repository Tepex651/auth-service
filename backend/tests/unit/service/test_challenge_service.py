from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from structlog.testing import capture_logs

from app.api.dependencies.service import get_challenge_service
from app.containers.enums import ChallengeType
from app.repository.challenge import ChallengeRepository
from app.service.challenge_service import ChallengeService
from app.settings import Settings, TokenSettings
from tests.settings import load_test_settings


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
async def test_challenge_uses_ttl_for_its_purpose(monkeypatch, mocker, async_hasher, challenge_type, ttl_seconds):
    monkeypatch.setenv("EMAIL_VERIFICATION_TTL", "PT1H")
    monkeypatch.setenv("MFA_SETUP_TTL", "PT10M")
    monkeypatch.setenv("MFA_CHALLENGE_TTL", "PT90S")
    settings = mocker.Mock(
        spec=Settings,
        token=load_test_settings(TokenSettings, secret_key="test-only-secret-key-for-challenge-ttl"),
    )
    repository_insert = mocker.patch.object(ChallengeRepository, "insert")
    now = datetime.now(UTC)
    mocker.patch("app.service.challenge_service.datetime").now.return_value = now
    service = get_challenge_service(settings, mocker.Mock(), async_hasher)

    await service.start_challenge(challenge_type, uuid4())

    assert repository_insert.await_args.kwargs["expires_at"] == now + timedelta(seconds=ttl_seconds)


async def test_challenge_log_omits_token_parts(mocker, async_hasher):
    challenge_type = ChallengeType.EMAIL_VERIFICATION
    repository = mocker.AsyncMock(spec=ChallengeRepository)
    service = ChallengeService(repository, async_hasher, {challenge_type: timedelta(minutes=10)})
    user_id = uuid4()

    with capture_logs() as logs:
        await service.start_challenge(challenge_type, user_id)

    assert logs == [
        {
            "event": "MFA challenge created",
            "challenge_type": challenge_type,
            "user_id": user_id,
            "log_level": "info",
        },
    ]
