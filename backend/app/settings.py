from datetime import timedelta
from functools import lru_cache
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.containers.enums import Environment, LogLevel


class SettingsBase(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


class AppSettings(SettingsBase):
    env: Environment = Environment.DEV
    version: str = "0.1.0"
    name: str = "Auth Service"
    app_host: str
    app_port: str
    public_base_url: str = "https://auth.localhost"
    browser_origins: list[str] | None = None
    metrics_token: SecretStr | None = None

    encryption_current_key: str
    encryption_previous_key: str | None = None
    bcrypt_cost: int = 12
    bcrypt_concurrency: int = Field(default=4, ge=1)

    log_level: LogLevel = LogLevel.INFO

    @field_validator("browser_origins")
    @classmethod
    def validate_browser_origins(cls, origins: list[str] | None) -> list[str] | None:
        for origin in origins or []:
            url = urlsplit(origin)
            if (
                url.scheme not in ("http", "https")
                or not url.hostname
                or "*" in origin
                or url.username is not None
                or origin != f"{url.scheme}://{url.netloc}"
            ):
                raise ValueError("BROWSER_ORIGINS must contain exact HTTP(S) origins")
        return origins

    @property
    def allowed_browser_origins(self) -> list[str]:
        if self.browser_origins is not None:
            return self.browser_origins
        if self.env == Environment.PROD:
            return []
        return ["https://auth.localhost", "http://localhost:8000"]

    @model_validator(mode="after")
    def validate_security(self):
        if self.env == Environment.PROD:
            if self.log_level == LogLevel.DEBUG:
                raise ValueError("DEBUG logging not allowed in production")
            if not (10 <= self.bcrypt_cost <= 14):
                raise ValueError(f"bcrypt_cost={self.bcrypt_cost} is too small for PROD (min 10)")

        return self


class DB_Settings(SettingsBase):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="DB_",
        extra="ignore",
    )

    host: str
    port: int
    user: str
    password: str
    name: str

    # Connection pool settings
    connection_pool_size: int = 5  # Number of connections to keep open
    connection_max_overflow: int = 10  # Extra connections allowed during peak load
    connection_pool_timeout: int = 30  # Seconds to wait for available connection
    connection_pool_recycle: int = 1800  # Recycle connections after 30 minutes

    # Echo SQL statements for debugging (disable in production)
    echo: bool = False

    @property
    def url(self) -> str:
        return f"postgresql://{self.user}:{self.password}@{self.host}:{self.port}/{self.name}"

    @property
    def url_async(self) -> str:
        return f"postgresql+asyncpg://{self.user}:{self.password}@{self.host}:{self.port}/{self.name}"


class SMTP_Settings(SettingsBase):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="SMTP_",
        extra="ignore",
    )

    token: str
    host: str
    port: int
    web_port: int


class RedisSettings(SettingsBase):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="REDIS_",
        extra="ignore",
    )

    host: str
    port: int


class AuthRateLimitSettings(SettingsBase):
    model_config = SettingsConfigDict(env_prefix="AUTH_RATE_LIMIT_")

    login_ip_email_attempts: int = Field(default=5, ge=1)
    login_ip_email_window_seconds: int = Field(default=300, ge=1)
    mfa_challenge_attempts: int = Field(default=5, ge=1)
    mfa_account_attempts: int = Field(default=20, ge=1)
    mfa_account_window_seconds: int = Field(default=300, ge=1)
    refresh_family_attempts: int = Field(default=12, ge=1)
    refresh_family_window_seconds: int = Field(default=60, ge=1)
    reset_email_attempts: int = Field(default=2, ge=1)
    reset_email_window_seconds: int = Field(default=60, ge=1)
    reset_challenge_attempts: int = Field(default=5, ge=1)


class TokenSettings(SettingsBase):
    jwt_algorithm: str = "HS256"
    secret_key: str

    refresh_ttl: timedelta = timedelta(days=7)
    access_ttl: timedelta = timedelta(seconds=30)
    reset_ttl: timedelta = timedelta(minutes=10)
    email_verification_ttl: timedelta = timedelta(days=1)
    mfa_setup_ttl: timedelta = timedelta(seconds=300)
    mfa_challenge_ttl: timedelta = timedelta(seconds=120)

    @model_validator(mode="after")
    def validate_security(self):
        if len(self.secret_key) < 32:
            raise ValueError("SECRET_KEY too short")

        return self


class Settings(SettingsBase):
    app: AppSettings = Field(default_factory=AppSettings)
    token: TokenSettings = Field(default_factory=TokenSettings)
    db: DB_Settings = Field(default_factory=DB_Settings)
    smtp: SMTP_Settings = Field(default_factory=SMTP_Settings)
    redis: RedisSettings = Field(default_factory=RedisSettings)
    auth_rate_limit: AuthRateLimitSettings = Field(default_factory=AuthRateLimitSettings)


@lru_cache
def get_settings() -> Settings:
    return Settings()
