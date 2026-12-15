from typing import Literal

from pydantic import JsonValue

from app.api.v1.schemas.base import BaseResponseSchema
from app.containers.enums import ProviderProtocol


class IdentityProviderResponse(BaseResponseSchema):
    id: str
    protocol: ProviderProtocol
    name: str
    enabled: bool
    config: dict[str, JsonValue]


class IdentityProviderListResponse(BaseResponseSchema):
    data: list[IdentityProviderResponse]
    count: int


class LoginProviderResponse(BaseResponseSchema):
    id: str
    name: str
    login_attribute: Literal["mail", "uid"]
