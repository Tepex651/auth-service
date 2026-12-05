from fastapi import status as http_status

from app.exceptions.base import DomainException


class AuthException(DomainException):
    """Authentication / authorization flow error"""


class InvalidCredentials(AuthException):
    error_type = "invalid_credentials"
    http_status = http_status.HTTP_401_UNAUTHORIZED
    message = "Email or password is invalid"


class AccountDisabled(AuthException):
    error_type = "account_disabled"
    http_status = http_status.HTTP_403_FORBIDDEN
    message = "User account is disabled"


class PasswordResetDeliveryFailed(Exception):
    """Trigger rollback before returning the generic password reset response."""


class InvalidRefreshToken(AuthException):
    error_type = "invalid_refresh_token"
    http_status = http_status.HTTP_401_UNAUTHORIZED
    message = "Refresh token is invalid or revoked"


class RefreshTokenReuseDetected(InvalidRefreshToken):
    """The transaction contains a family revocation that must be committed."""


class RefreshTokenExpired(AuthException):
    error_type = "refresh_token_expired"
    http_status = http_status.HTTP_401_UNAUTHORIZED
    message = "Refresh token expired"


class InvalidSession(AuthException):
    error_type = "invalid_session"
    http_status = http_status.HTTP_401_UNAUTHORIZED
    message = "Invalid authentication credentials"


class UntrustedOrigin(AuthException):
    error_type = "untrusted_origin"
    http_status = http_status.HTTP_403_FORBIDDEN
    message = "Request origin is not allowed"


class InvalidCSRFToken(AuthException):
    error_type = "invalid_csrf_token"
    http_status = http_status.HTTP_403_FORBIDDEN
    message = "CSRF token is missing or invalid"
