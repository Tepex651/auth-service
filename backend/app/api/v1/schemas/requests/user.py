from typing import Annotated, Literal, Self

from pydantic import AfterValidator, ConfigDict, EmailStr, Field, SecretStr, StringConstraints, model_validator

from app.api.v1.schemas.base import BaseRequestSchema
from app.api.v1.schemas.requests.identity_provider import ProviderID
from app.constants import USER_EMAIL_MAX_LENGTH, USERNAME_MAX_LENGTH, Roles
from app.security.password_policy import validate_new_password
from app.security.stateful_token import SELECTOR_VALIDATOR_PATTERN

NewPassword = Annotated[SecretStr, AfterValidator(validate_new_password)]


class CreateUserRequest(BaseRequestSchema):
    username: str = Field(max_length=USERNAME_MAX_LENGTH)
    password: NewPassword
    email: EmailStr = Field(max_length=USER_EMAIL_MAX_LENGTH)
    mfa_enabled: bool = False


class LoginUserRequest(BaseRequestSchema):
    email: EmailStr
    password: SecretStr
    provider_id: None = None


class LDAPLoginRequest(BaseRequestSchema):
    model_config = ConfigDict(extra="forbid")

    provider_id: ProviderID
    login: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    password: SecretStr = Field(max_length=4096)


LoginRequest = LoginUserRequest | LDAPLoginRequest


class ChangeUserPasswordRequest(BaseRequestSchema):
    old_password: SecretStr
    new_password: NewPassword


class ResetUserPasswordRequest(BaseRequestSchema):
    email: EmailStr


class ConfirmResetUserPasswordRequest(BaseRequestSchema):
    token: str = Field(pattern=SELECTOR_VALIDATOR_PATTERN)
    new_password: NewPassword
    confirm_password: SecretStr

    @model_validator(mode="after")
    def validate_equal_passwords(self) -> Self:
        if self.new_password.get_secret_value() != self.confirm_password.get_secret_value():
            raise ValueError("Passwords don't match")

        return self


class UserListQuery(BaseRequestSchema):
    limit: int = Field(100, ge=1, le=1000)
    offset: int = Field(0, ge=0)
    sort_by: str = Field("created_at", min_length=2, max_length=50)
    sort_order: Literal["asc", "desc"] = Field("asc")


class UpdateUserRoleRequest(BaseRequestSchema):
    role: Roles


class ActivateUserRequest(BaseRequestSchema):
    active: bool
