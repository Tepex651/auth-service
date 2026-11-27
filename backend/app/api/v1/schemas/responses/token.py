from app.api.v1.schemas.base import BaseResponseSchema
from app.api.v1.schemas.responses.mfa import MFARequiredResponse


class AuthenticationSuccessResponse(BaseResponseSchema):
    message: str = "Authentication successful"


LoginResponse = AuthenticationSuccessResponse | MFARequiredResponse
