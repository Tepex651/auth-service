from typing import Any

from sqlalchemy import Boolean, CheckConstraint, Enum, String, Text, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.schema import conv

from app.containers.enums import ProviderProtocol
from app.db.models.base import Base


class IdentityProvider(Base):
    __tablename__ = "identity_providers"
    __table_args__ = (
        CheckConstraint("jsonb_typeof(config) = 'object'", name=conv("ck_identity_providers_config_object")),
        CheckConstraint(
            f"protocol = '{ProviderProtocol.SAML.value}' OR encrypted_secret IS NOT NULL",
            name=conv("ck_identity_providers_secret"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    protocol: Mapped[ProviderProtocol] = mapped_column(
        Enum(
            ProviderProtocol,
            values_callable=lambda enum_class: [member.value for member in enum_class],
            native_enum=False,
            length=16,
            create_constraint=True,
            validate_strings=True,
            name=conv("ck_identity_providers_protocol"),
        )
    )
    name: Mapped[str] = mapped_column(String(100))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=true())
    config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    encrypted_secret: Mapped[str | None] = mapped_column(Text)
