from app.containers.auth import AuthResult
from app.containers.identity import LoginCredentials
from app.service.authentication_service import AuthenticationService
from app.service.identity_service import IdentityService


class IAMService:
    def __init__(self, identity_service: IdentityService, authentication_service: AuthenticationService) -> None:
        self.identity_service = identity_service
        self.authentication_service = authentication_service

    async def sign_in(self, provider_id: str | None, credentials: LoginCredentials) -> AuthResult:
        source = await self.identity_service.resolve_login_source(provider_id)
        principal = await self.authentication_service.verify_credentials(source, credentials)
        user = await self.identity_service.resolve_user(principal)
        return await self.authentication_service.continue_login(user)
