"""Track refresh token families and distinguish rotation from revocation."""

import sqlalchemy as sa
from alembic import op

revision = "8b1c61b819f4"
down_revision = "e7ad3c915b42"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tokens", sa.Column("family_id", sa.Uuid(), nullable=True))
    # Legacy rows have no rotation history. Each starts as a separate family.
    op.execute(sa.text("UPDATE tokens SET family_id = id"))
    op.alter_column("tokens", "family_id", nullable=False)
    op.create_index(op.f("ix_tokens_family_id"), "tokens", ["family_id"])
    op.add_column("tokens", sa.Column("rotated", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column("tokens", "rotated")
    op.drop_index(op.f("ix_tokens_family_id"), table_name="tokens")
    op.drop_column("tokens", "family_id")
