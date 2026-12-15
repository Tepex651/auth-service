from app.exceptions.base import DomainException


class IdentityProviderNotFound(DomainException):
    error_type = "identity_provider_not_found"
    http_status = 404


class IdentityProviderAlreadyExists(DomainException):
    error_type = "identity_provider_already_exists"
    http_status = 409


class IdentityProviderInUse(DomainException):
    error_type = "identity_provider_in_use"
    http_status = 409


class IdentityProviderSecretRequired(DomainException):
    error_type = "identity_provider_secret_required"
    http_status = 422


class InvalidIdentityProviderConfiguration(DomainException):
    error_type = "invalid_identity_provider_configuration"
    http_status = 422
