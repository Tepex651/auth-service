from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, SecretStr

from app.constants import Roles


@dataclass(frozen=True)
class CreateUserData:
    username: str
    email: str
    password: SecretStr | None = None
    role: Roles = Roles.USER
    email_confirmed_at: datetime | None = None


class UpdateUserData(BaseModel):
    last_login_at: datetime | None = None
    email_confirmed: bool | None = None
