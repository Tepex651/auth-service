from app.api.v1.schemas.base import BaseRequestSchema


class LogoutRequest(BaseRequestSchema):
    refresh_token: str
