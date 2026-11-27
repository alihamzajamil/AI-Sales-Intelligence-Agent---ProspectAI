from functools import lru_cache
from typing import Annotated, Literal, Self

from pydantic import Field, PostgresDsn, RedisDsn, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

Environment = Literal["development", "test", "production"]


class Settings(BaseSettings):
    """Runtime configuration, read from environment variables (and `.env` in development).

    Nothing environment-specific is hardcoded elsewhere in the codebase; anything that
    differs between a laptop, CI and production belongs here.
    """

    # hide_input_in_errors: a rejected value (e.g. a too-short JWT secret) must not be
    # echoed into startup logs by the validation error.
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    app_name: str = "ProspectAI"
    environment: Environment = "development"
    log_level: str = "INFO"
    # JSON logs are the right default for containers; plain console output is easier to
    # read while developing locally.
    log_json: bool = True

    database_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://prospectai:prospectai@localhost:5434/prospectai")
    )
    database_pool_size: int = 10
    database_echo: bool = False

    redis_url: RedisDsn = Field(default=RedisDsn("redis://localhost:6379/0"))

    # Must match the embedding model's output size. It is baked into the vector column
    # when the schema migration runs, so changing it later requires a new migration.
    embedding_dim: int = Field(default=1536, gt=0, le=4096)

    # NoDecode lets us accept a plain comma-separated list instead of requiring JSON.
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]

    # Password given to every demo user created by the seed script. There is no default on
    # purpose: demo credentials must be chosen per environment, never shipped in code.
    seed_demo_password: SecretStr | None = None

    # --- Authentication ---
    # Required, no default: a missing secret must stop the app from starting rather than
    # fall back to a value an attacker could guess. Generate one with
    # `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
    jwt_secret_key: SecretStr = Field(min_length=32)
    jwt_issuer: str = "prospectai"
    jwt_audience: str = "prospectai-api"
    # Access tokens are stateless and can't be revoked, so they are kept short-lived;
    # sessions are extended through rotating refresh tokens instead.
    access_token_ttl_seconds: int = Field(default=15 * 60, gt=0)
    refresh_token_ttl_seconds: int = Field(default=7 * 24 * 3600, gt=0)
    # Browsers treat http://localhost as a secure context, but some HTTP clients don't;
    # local setups may disable this. Production refuses to start without it (see below).
    refresh_cookie_secure: bool = True

    # Fixed-window limits on login attempts. The per-email limit slows password guessing
    # against one account; the per-IP limit slows spraying across many accounts.
    login_attempts_per_email: int = Field(default=10, gt=0)
    login_attempts_per_ip: int = Field(default=30, gt=0)
    login_window_seconds: int = Field(default=15 * 60, gt=0)
    refresh_attempts_per_ip: int = Field(default=60, gt=0)

    # Readiness checks must fail fast; a hung dependency should not hang the probe.
    health_check_timeout_seconds: float = 2.0

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("jwt_secret_key")
    @classmethod
    def _reject_placeholder_secret(cls, value: SecretStr) -> SecretStr:
        # The .env.example placeholder is long enough to pass the length check, so it is
        # rejected explicitly: copying the example file must not yield a known secret.
        if value.get_secret_value().startswith("replace-with"):
            raise ValueError("jwt_secret_key is still the .env.example placeholder")
        return value

    @model_validator(mode="after")
    def _enforce_production_safety(self) -> Self:
        if self.is_production and not self.refresh_cookie_secure:
            raise ValueError("refresh_cookie_secure must be enabled in production")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
