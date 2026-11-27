"""Allow accounts with the same username."""

from alembic import op

revision = "e7ad3c915b42"
down_revision = "8414523ec327"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f("uq_users_username"), "users", type_="unique")


def downgrade() -> None:
    op.create_unique_constraint(op.f("uq_users_username"), "users", ["username"])
