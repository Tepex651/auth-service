"""Track the last accepted TOTP step for each MFA factor."""

import sqlalchemy as sa
from alembic import op

revision = "f42f7903a3c1"
down_revision = "8b1c61b819f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("user_mfa", sa.Column("last_accepted_totp_step", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("user_mfa", "last_accepted_totp_step")
