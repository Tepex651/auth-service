"""Add identity providers and external account links."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "af5ef5ee91aa"
down_revision = "f42f7903a3c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "identity_providers",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("protocol", sa.String(16), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("config", JSONB(), nullable=False),
        sa.Column("encrypted_secret", sa.Text(), nullable=True),
        sa.CheckConstraint("protocol IN ('ldap', 'oidc', 'saml')", name=op.f("ck_identity_providers_protocol")),
        sa.CheckConstraint("jsonb_typeof(config) = 'object'", name=op.f("ck_identity_providers_config_object")),
        sa.CheckConstraint(
            "protocol = 'saml' OR encrypted_secret IS NOT NULL", name=op.f("ck_identity_providers_secret")
        ),
    )
    op.create_table(
        "external_identities",
        sa.Column("provider_id", sa.String(64), primary_key=True),
        sa.Column("subject_id", sa.String(255), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    )
    op.create_index(op.f("ix_external_identities_user_id"), "external_identities", ["user_id"])


def downgrade() -> None:
    op.drop_table("external_identities")
    op.drop_table("identity_providers")
