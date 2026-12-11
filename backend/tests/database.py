import os
from collections.abc import Collection
from uuid import UUID

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.containers.enums import Environment
from app.db.models.challenge import Challenge
from app.db.models.token import Token
from app.db.models.user import User
from app.settings import DB_Settings


def local_database_settings() -> DB_Settings:
    if os.environ.get("ENV") == Environment.PROD:
        pytest.fail("Tests that write to DB_NAME are disabled in production", pytrace=False)
    settings = DB_Settings.model_validate({})
    if settings.host not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail("Tests that write to DB_NAME require a loopback PostgreSQL host", pytrace=False)
    return settings


async def delete_test_users(session: AsyncSession, ids: Collection[UUID]) -> None:
    if not ids:
        return
    await session.execute(delete(Challenge).where(Challenge.user_id.in_(ids)))
    await session.execute(delete(Token).where(Token.user_id.in_(ids)))
    # The foreign key from user_mfa cascades when its user is deleted.
    await session.execute(delete(User).where(User.id.in_(ids)))
