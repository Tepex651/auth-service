from pydantic import SecretStr

MIN_PASSWORD_LENGTH = 4
BCRYPT_MAX_PASSWORD_BYTES = 72


def validate_new_password(password: SecretStr) -> SecretStr:
    value = password.get_secret_value()
    if len(value) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password too short (minimum {MIN_PASSWORD_LENGTH} characters)")
    if "\x00" in value:
        raise ValueError("Invalid characters in password")
    if len(value.encode("utf-8")) > BCRYPT_MAX_PASSWORD_BYTES:
        raise ValueError(f"Password too long (maximum {BCRYPT_MAX_PASSWORD_BYTES} bytes in UTF-8)")
    return password
