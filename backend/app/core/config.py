from decimal import Decimal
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

    # --- LLM provider (any OpenAI-compatible API: OpenAI, Groq, OpenRouter, vLLM, Ollama) ---
    # With no API key the AI features report "not configured"; nothing is faked.
    llm_api_key: SecretStr | None = None
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_temperature: float = Field(default=0.2, ge=0, le=2)
    # Caps output length (and so cost) of every call.
    llm_max_output_tokens: int = Field(default=1500, gt=0)
    # Newer OpenAI models only accept `max_completion_tokens`; most compatible providers
    # still expect `max_tokens`.
    llm_max_tokens_param: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"
    # `json_schema` sends the schema to the provider; `json_object` (more widely supported)
    # only asks for JSON and puts the schema in the prompt. Output is validated either way.
    llm_structured_output_mode: Literal["json_schema", "json_object"] = "json_object"
    llm_timeout_seconds: float = Field(default=45, gt=0)
    # Transport-level retries (timeouts, 429, 5xx) with backoff, handled by the SDK.
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    # Extra attempts when the model returns JSON that fails schema validation.
    llm_max_repair_attempts: int = Field(default=1, ge=0, le=3)
    # When a generated email fails the grounding check (unsupported facts, invented
    # figures, generic content), how many more attempts to make with the problems spelled
    # out. The final draft is saved with its grounding report either way.
    outreach_grounding_retries: int = Field(default=1, ge=0, le=3)
    # Per-user ceiling on AI calls, so one account can't run up unbounded provider cost.
    llm_calls_per_user_per_hour: int = Field(default=300, gt=0)
    # USD per million tokens, used for cost reporting. Left at 0 the reported cost is 0:
    # set these to your provider's published prices.
    llm_input_cost_per_million: Decimal = Field(default=Decimal(0), ge=0)
    llm_output_cost_per_million: Decimal = Field(default=Decimal(0), ge=0)

    # --- Sales agent ---
    # Hard limits per run. Hitting one ends the run with whatever it has found so far,
    # clearly marked, rather than letting a confused agent loop or spend without bound.
    agent_max_graph_steps: int = Field(default=25, ge=5, le=200)
    agent_max_tool_calls: int = Field(default=60, ge=1, le=500)
    # Counts every model call, including those made inside tools (scoring, outreach).
    agent_max_llm_calls: int = Field(default=40, ge=1, le=500)
    agent_run_timeout_seconds: float = Field(default=300, gt=0)
    agent_tool_timeout_seconds: float = Field(default=60, gt=0)
    # Extra attempts for a tool call that fails transiently (timeouts, provider outages).
    agent_tool_retries: int = Field(default=2, ge=0, le=5)
    # Base delay between those attempts; doubles each time.
    agent_tool_retry_backoff_seconds: float = Field(default=0.5, ge=0)
    agent_max_candidates: int = Field(default=15, ge=1, le=50)
    agent_max_drafts: int = Field(default=3, ge=0, le=10)
    agent_runs_per_user_per_hour: int = Field(default=10, gt=0)
    agent_max_active_runs_per_user: int = Field(default=2, gt=0)

    # --- Background jobs ---
    celery_broker_url: RedisDsn = Field(default=RedisDsn("redis://localhost:6379/1"))

    # Embeddings default to the LLM provider's endpoint and key.
    embedding_api_key: SecretStr | None = None
    embedding_base_url: str | None = None
    embedding_model: str = "text-embedding-3-small"
    embedding_cost_per_million: Decimal = Field(default=Decimal(0), ge=0)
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

    @field_validator("llm_api_key", "embedding_api_key", "embedding_base_url", mode="before")
    @classmethod
    def _blank_means_unset(cls, value: object) -> object:
        # `LLM_API_KEY=` in a .env file should mean "not configured", not an empty key.
        if isinstance(value, str) and not value.strip():
            return None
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
    def llm_configured(self) -> bool:
        return self.llm_api_key is not None

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
