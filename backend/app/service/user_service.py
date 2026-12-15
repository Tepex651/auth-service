from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

import structlog
from pydantic import EmailStr, SecretStr

from app.constants import USER_EMAIL_MAX_LENGTH, USERNAME_MAX_LENGTH, Roles
from app.containers.identity import ExternalPrincipal
from app.containers.user import LocalUserRegistration
from app.db.models.user import User
from app.exceptions.auth import AccountDisabled, InvalidCredentials
from app.exceptions.identity import ExternalIdentityEmailRequired
from app.exceptions.user import (
    InvalidCurrentPassword,
    RoleNotFound,
    UserAlreadyExists,
    UserNotFound,
)
from app.logger import logger
from app.repository.role import RoleRepository
from app.repository.user import UserRepository
from app.security.hasher import AsyncSecureHasher
from app.security.password_policy import BCRYPT_MAX_PASSWORD_BYTES


class UserService:
    def __init__(
        self,
        user_repository: UserRepository,
        role_repository: RoleRepository,
        hasher: AsyncSecureHasher,
    ) -> None:
        self.hasher = hasher
        self.user_repository = user_repository
        self.role_repository = role_repository
        self.logger = structlog.get_logger(__name__)

    async def authenticate(self, email: EmailStr, password: SecretStr) -> User:
        self.logger.info("Start authen")
        secret = password.get_secret_value()
        if len(secret.encode()) > BCRYPT_MAX_PASSWORD_BYTES:
            raise InvalidCredentials("Wrong pass")
        user = await self.user_repository.get_by_email(email)

        local_hash = user.hashed_password if user else None
        hash_to_verify = local_hash if local_hash is not None else self.hasher.dummy_hash
        if not await self.hasher.verify(secret, hash_to_verify):
            self.logger.info("Wrong pass")
            raise InvalidCredentials("Wrong pass")

        if not user or local_hash is None:
            raise InvalidCredentials()

        if not user.active:
            raise AccountDisabled()

        if not user.email_confirmed:
            raise AccountDisabled()

        self.logger.info("User authenticated")

        return user

    async def create_user(self, account: LocalUserRegistration | ExternalPrincipal) -> User:
        if isinstance(account, LocalUserRegistration):
            username = account.username
            email = account.email
            role = account.role
            password = account.password
            email_confirmed_at = None
        else:
            email = account.email
            if email is None or len(email) > USER_EMAIL_MAX_LENGTH:
                raise ExternalIdentityEmailRequired()
            username = (account.username or email.split("@", 1)[0])[:USERNAME_MAX_LENGTH]
            role = Roles.USER
            password = None
            email_confirmed_at = datetime.now(UTC)

        if not (user_role := await self.role_repository.get_by_name(role.value)):
            self.logger.warning("Role not found", username=username, role_name=role.value)
            raise RoleNotFound()

        hashed_password = await self.hasher.hash(password.get_secret_value()) if password is not None else None

        user = await self.user_repository.insert(
            username=username,
            hashed_password=hashed_password,
            email=email,
            role_id=user_role.id,
            email_confirmed_at=email_confirmed_at,
        )
        if user is None:
            self.logger.warning("Email already registered", username=username, role_name=user_role.name)
            raise UserAlreadyExists()

        return user

    async def get_user(self, user_id: UUID) -> User:
        if not (user := await self.user_repository.get_by_id(user_id=user_id)):
            logger.warning("User not found", user_id=user_id)
            raise UserNotFound()

        return user

    async def get_user_by_email(self, email: str) -> User:
        if not (user := await self.user_repository.get_by_email(email=email)):
            logger.warning("User not found", email=email)
            raise UserNotFound()

        return user

    async def find_user_by_email(self, email: str) -> User | None:
        return await self.user_repository.get_by_email(email=email)

    async def get_users(
        self,
        limit: int = 100,
        offset: int = 0,
        sort_by: str = "created_at",
        sort_order: str = "asc",
    ) -> tuple[Sequence[User], int]:
        return await self.user_repository.list(
            limit=limit,
            offset=offset,
            sort_by=sort_by,
            sort_order=sort_order,
        )

    async def assign_role(self, user_id: UUID, role_name: Roles) -> None:
        if not (new_role := await self.role_repository.get_by_name(name=role_name.value)):
            self.logger.warning("Role not found", user_id=user_id, role_name=role_name)
            raise RoleNotFound()

        if not await self.user_repository.update_role(user_id=user_id, role_id=new_role.id):
            logger.warning("User not found", user_id=user_id)
            raise UserNotFound()

    async def set_active(self, user_id: UUID, active: bool) -> None:
        if not await self.user_repository.update_active(user_id=user_id, active=active):
            logger.warning("User not found", user_id=user_id)
            raise UserNotFound()

    async def update_last_login_now(self, user_id: UUID) -> None:
        now = datetime.now(UTC)
        if not await self.user_repository.update_last_login(user_id=user_id, last_login_at=now):
            logger.warning("User not found", user_id=user_id)
            raise UserNotFound()

    async def update_mfa_state(self, user_id: UUID, mfa_enabled: bool) -> None:
        if not await self.user_repository.update_mfa_state(user_id=user_id, mfa_enabled=mfa_enabled):
            logger.warning("User not found", user_id=user_id)
            raise UserNotFound()

    async def set_password(self, user_id: UUID, new_password: SecretStr) -> None:
        hashed_password = await self.hasher.hash(new_password.get_secret_value())

        if not await self.user_repository.update_password(user_id=user_id, hashed_password=hashed_password):
            logger.warning("User not found", user_id=user_id)
            raise UserNotFound()

    async def change_password(self, user_id: UUID, old_password: SecretStr, new_password: SecretStr) -> User:
        user = await self.get_user(user_id=user_id)

        if user.hashed_password is None or not await self.hasher.verify(
            old_password.get_secret_value(), user.hashed_password
        ):
            logger.warning("Wrong password", user_id=user_id)
            raise InvalidCurrentPassword()

        await self.set_password(user_id=user_id, new_password=new_password)

        return user

    async def confirm_email(self, user_id: UUID, email_confirmed: bool) -> None:
        if not await self.user_repository.update(user_id=user_id, email_confirmed=email_confirmed):
            logger.warning("User not found", user_id=user_id)
            raise UserNotFound()
