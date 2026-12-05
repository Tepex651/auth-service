from enum import StrEnum

USERNAME_MAX_LENGTH = 50
USER_EMAIL_MAX_LENGTH = 50


class Roles(StrEnum):
    ADMIN = "admin"
    USER = "user"


class Resources(StrEnum):
    USER = "user"
    ROLE = "role"
    PERMISSION = "permission"
    TOKEN = "token"  # noqa: S105


class Actions(StrEnum):
    MANAGE = "manage"
    READ = "read"
