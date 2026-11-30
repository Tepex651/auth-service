from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.db.models.token import Token
from app.db.models.user import User
from app.repository.base import BaseRepository


class TokenRepository(BaseRepository[Token]):
    model = Token

    async def insert(
        self, selector: str, validator_hash: str, user_id: UUID, expires_at: datetime, family_id: UUID
    ) -> Token | None:
        stmt = insert(Token).values(
            selector=selector,
            validator_hash=validator_hash,
            user_id=user_id,
            expires_at=expires_at,
            family_id=family_id,
        )
        stmt = stmt.on_conflict_do_nothing(index_elements=["selector"])
        stmt = stmt.returning(Token)

        result = await self.session.execute(stmt)

        return result.scalar_one_or_none()

    async def get_by_user_id(self, user_id: UUID) -> Token | None:
        stmt = select(Token).where(Token.user_id == user_id)

        result = await self.session.execute(stmt)

        return result.scalar_one_or_none()

    async def get_by_selector(self, selector: str) -> Token | None:
        stmt = select(Token).where(Token.selector == selector).execution_options(populate_existing=True)

        result = await self.session.execute(stmt)

        return result.scalar_one_or_none()

    async def lock_for_user(self, user_id: UUID) -> None:
        # FOR NO KEY UPDATE also serializes with password changes, without
        # blocking foreign-key checks for new tokens and challenges.
        stmt = select(User.id).where(User.id == user_id).with_for_update(key_share=True)
        await self.session.execute(stmt)

    async def revoke_family(self, *, family_id: UUID, user_id: UUID) -> None:
        stmt = (
            update(Token)
            .where(Token.family_id == family_id, Token.user_id == user_id, Token.revoked.is_(False))
            .values(revoked=True)
        )

        await self.session.execute(stmt)

    async def rotate_active_by_id(self, token_id: UUID, user_id: UUID) -> UUID | None:
        stmt = (
            update(Token)
            .where(
                Token.id == token_id,
                Token.user_id == user_id,
                Token.revoked.is_(False),
                Token.expires_at > func.clock_timestamp(),
            )
            .values(revoked=True, rotated=True)
            .returning(Token.family_id)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def revoke_by_user_id(
        self,
        user_id: UUID,
    ) -> None:
        stmt = update(Token).where(Token.user_id == user_id, Token.revoked.is_(False)).values(revoked=True)

        await self.session.execute(stmt)

    async def delet_by_user_id(
        self,
        user_id: UUID,
    ) -> None:
        stmt = delete(Token).where(Token.user_id == user_id)

        await self.session.execute(stmt)
