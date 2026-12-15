from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, EmailStr, SecretStr

from app.constants import Roles


class CreateUserData(BaseModel):
    username: str
    hashed_password: str
    email: EmailStr


class UpdateUserData(BaseModel):
    last_login_at: datetime | None = None
    email_confirmed: bool | None = None


@dataclass(frozen=True)
class LocalUserRegistration:
    username: str
    email: str
    password: SecretStr
    role: Roles = Roles.USER
