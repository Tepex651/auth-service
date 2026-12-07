from datetime import UTC, datetime

import pyotp
import pytest

from app.service.mfa.methods import TotpMethod


@pytest.mark.parametrize(("offset", "accepted"), [(-2, False), (-1, True), (0, True), (1, True), (2, False)])
def test_totp_returns_the_matching_step_within_one_step_window(mocker, offset, accepted):
    now = datetime(2026, 1, 1, tzinfo=UTC)
    mocker.patch("app.service.mfa.methods.datetime").now.return_value = now
    secret = "JBSWY3DPEHPK3PXP"
    totp = pyotp.TOTP(secret)
    code = totp.at(now, counter_offset=offset)

    expected = totp.timecode(now) + offset if accepted else None
    assert TotpMethod().match_step(secret, code) == expected
