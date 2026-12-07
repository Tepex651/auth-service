from abc import ABC, abstractmethod
from datetime import UTC, datetime

import pyotp
from pyotp.utils import strings_equal


class MFAMethod(ABC):
    @abstractmethod
    def generate_secret(self) -> str: ...

    @abstractmethod
    def provisioning_uri(self, secret: str, user_email: str) -> str: ...

    @abstractmethod
    def match_step(self, secret: str, code: str) -> int | None: ...


class TotpMethod(MFAMethod):
    def generate_secret(self) -> str:
        return pyotp.random_base32()

    def provisioning_uri(self, secret: str, user_email: str) -> str:
        return pyotp.TOTP(secret).provisioning_uri(name=user_email, issuer_name="IAM")

    def match_step(self, secret: str, code: str) -> int | None:
        totp = pyotp.TOTP(secret)
        current_step = totp.timecode(datetime.now(UTC))
        # If the digits match more than one step, claim the newest match.
        for step in (current_step + 1, current_step, current_step - 1):
            if step >= 0 and strings_equal(code, totp.generate_otp(step)):
                return step
        return None
