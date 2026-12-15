import argparse
import asyncio
import sys
import warnings
from getpass import GetPassWarning, getpass

from pydantic import EmailStr, SecretStr, TypeAdapter, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.dependencies.service import get_user_service
from app.api.v1.schemas.requests.user import CreateUserRequest
from app.constants import Roles
from app.containers.user import LocalUserRegistration
from app.exceptions.user import RoleNotFound, UserAlreadyExists, UserNotFound
from app.security.hasher import AsyncSecureHasher
from app.settings import AppSettings, DB_Settings


async def create_admin_account(db: DB_Settings, account: CreateUserRequest, bcrypt_cost: int) -> None:
    engine = create_async_engine(db.url_async, hide_parameters=True)
    try:
        async with (
            AsyncSecureHasher.create(bcrypt_cost, concurrency=1) as hasher,
            async_sessionmaker(engine).begin() as session,
        ):
            user_service = get_user_service(db_session=session, hasher=hasher)
            user = await user_service.create_user(
                LocalUserRegistration(account.username, account.email, account.password, role=Roles.ADMIN)
            )
            await user_service.confirm_email(user.id, email_confirmed=True)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Auth Service maintenance commands")
    commands = parser.add_subparsers(required=True)
    create_admin = commands.add_parser("create-admin", help="Create a confirmed administrator")
    parser.parse_args()

    try:
        db = DB_Settings.model_validate({})
        app = AppSettings.model_validate({})
    except ValidationError as exc:
        fields = ", ".join(".".join(map(str, error["loc"])) or "settings" for error in exc.errors(include_input=False))
        create_admin.error(f"Invalid configuration: {fields}")

    try:
        raw_email = input("Email: ").strip()
        email = TypeAdapter(EmailStr).validate_python(raw_email)
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("Password: ")
            confirmation = getpass("Confirm password: ")
    except KeyboardInterrupt:
        create_admin.exit(130, "\nCancelled.\n")
    except (EOFError, GetPassWarning):
        create_admin.error("An interactive terminal is required to enter the email and password.")
    except ValidationError:
        create_admin.error("Enter a valid email address.")

    if password != confirmation:
        create_admin.error("Passwords do not match.")
    username = email.split("@", 1)[0]

    try:
        account = CreateUserRequest(email=email, username=username, password=SecretStr(password))
    except ValidationError as exc:
        messages = "; ".join(f"{error['loc'][0]}: {error['msg']}" for error in exc.errors(include_input=False))
        create_admin.error(messages)

    try:
        asyncio.run(create_admin_account(db, account, app.bcrypt_cost))
    except RoleNotFound:
        create_admin.exit(1, "The admin role is missing. Run the database migrations first.\n")
    except UserAlreadyExists:
        create_admin.exit(1, "A user with this email already exists.\n")
    except UserNotFound:
        create_admin.exit(1, "Could not confirm the administrator account.\n")
    except (SQLAlchemyError, OSError):
        create_admin.exit(1, "Database operation failed. Check the connection settings and database migrations.\n")

    sys.stdout.write(f"Created administrator {account.email}.\n")


if __name__ == "__main__":
    main()
