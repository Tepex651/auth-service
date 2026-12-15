from sqlalchemy import select

from app.db.models.external_identity import ExternalIdentity
from app.db.models.user import User
from app.repository.base import BaseRepository


class ExternalIdentityRepository(BaseRepository[ExternalIdentity]):
    """Store and resolve links from external provider subjects to IAM users."""

    async def get_user(self, provider_id: str, subject_id: str) -> User | None:
        stmt = (
            select(User)
            .join(ExternalIdentity, ExternalIdentity.user_id == User.id)
            .where(ExternalIdentity.provider_id == provider_id, ExternalIdentity.subject_id == subject_id)
        )
        return await self.session.scalar(stmt)

    def add(self, provider_id: str, subject_id: str, user: User) -> None:
        self.session.add(ExternalIdentity(provider_id=provider_id, subject_id=subject_id, user_id=user.id))
