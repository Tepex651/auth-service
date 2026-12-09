"""default_values

Revision ID: 8414523ec327
Revises: d7f5e2ce86b2
Create Date: 2026-04-08 13:20:12.410396

Seed the system roles required by the application.
"""

from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "8414523ec327"
down_revision: Union[str, Sequence[str], None] = "d7f5e2ce86b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        INSERT INTO roles (name, description)
        VALUES
            ('admin', 'Default admin role'),
            ('user', 'Default user role')
        ON CONFLICT (name) DO NOTHING;
    """)


def downgrade() -> None:
    """Downgrade schema."""
    pass
