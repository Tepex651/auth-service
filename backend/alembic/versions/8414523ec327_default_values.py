"""default_values

Revision ID: 8414523ec327
Revises: d7f5e2ce86b2
Create Date: 2026-04-08 13:20:12.410396

Passwords are loaded from environment variables (BOOTSTRAP_ADMIN_PASSWORD, BOOTSTRAP_USER_PASSWORD).
If not set, a random password is generated and printed to stdout.
"""

import os
import secrets

import bcrypt
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "8414523ec327"
down_revision: Union[str, Sequence[str], None] = "d7f5e2ce86b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _get_bootstrap_password(username: str) -> str:
    """Get password from environment variable or generate a random one."""
    env_var = f"BOOTSTRAP_{username.upper()}_PASSWORD"
    password = os.environ.get(env_var)
    if password:
        return password
    generated = secrets.token_urlsafe(16)
    print(f"[WARNING] {env_var} not set — generated random password for '{username}': {generated}")
    return generated


def _hash_password(password: str) -> str:
    """Hash password with bcrypt for use in SQL INSERT."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def upgrade() -> None:
    # Part 1: Roles (idempotent)
    op.execute("""
        INSERT INTO roles (name, description)
        VALUES
            ('admin', 'Default admin role'),
            ('user', 'Default user role')
        ON CONFLICT (name) DO NOTHING;
    """)

    # Part 2: Default users (idempotent)
    # Passwords are hashed at migration time — never stored in code.
    admin_password = _get_bootstrap_password("admin")
    user_password = _get_bootstrap_password("user")
    admin_hash = _hash_password(admin_password)
    user_hash = _hash_password(user_password)

    op.execute(f"""
        DO $$
        DECLARE
            admin_id INT;
            user_id INT;
        BEGIN
            SELECT id INTO STRICT admin_id FROM roles WHERE name = 'admin';
            SELECT id INTO STRICT user_id FROM roles WHERE name = 'user';

            INSERT INTO users (
                id, email, username, hashed_password, role_id,
                mfa_enabled, active, email_confirmed, created_at
            )
            VALUES
                (
                    '2eed4de9-16a5-4ed8-baab-8aca7fa4978a',
                    'admin@test.com',
                    'admin',
                    '{admin_hash}',
                    admin_id,
                    FALSE,
                    TRUE,
                    TRUE,
                    NOW()
                ),
                (
                    '2eed4de9-16a5-4ed8-baab-8aca7fa4978b',
                    'user@test.com',
                    'user',
                    '{user_hash}',
                    user_id,
                    FALSE,
                    TRUE,
                    TRUE,
                    NOW()
                )
            ON CONFLICT (email) DO NOTHING;

            RAISE NOTICE 'Bootstrap IAM completed!';
        END $$;
    """)


def downgrade() -> None:
    """Downgrade schema."""
    pass
