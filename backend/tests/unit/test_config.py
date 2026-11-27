import pytest
from pydantic import ValidationError

from app.core.config import Settings

VALID_SECRET = "x" * 48


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Settings are built with _env_file=None below; this keeps the developer's shell
    # environment from leaking into the assertions.
    for name in ("JWT_SECRET_KEY", "ENVIRONMENT", "REFRESH_COOKIE_SECURE", "CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("JWT_SECRET_KEY", VALID_SECRET)


def test_cors_origins_accept_comma_separated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173, https://app.prospectai.example")

    settings = Settings(_env_file=None)

    assert settings.cors_origins == ["http://localhost:5173", "https://app.prospectai.example"]


def test_rejects_non_postgres_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "mysql://root@localhost/prospectai")

    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None)


def test_jwt_secret_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET_KEY")

    with pytest.raises(ValidationError, match="jwt_secret_key"):
        Settings(_env_file=None)


def test_short_jwt_secret_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET_KEY", "too-short")

    with pytest.raises(ValidationError, match="jwt_secret_key"):
        Settings(_env_file=None)


def test_example_placeholder_secret_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET_KEY", "replace-with-a-long-random-secret-at-least-32-chars")

    with pytest.raises(ValidationError, match="placeholder"):
        Settings(_env_file=None)


def test_production_requires_secure_refresh_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("REFRESH_COOKIE_SECURE", "false")

    with pytest.raises(ValidationError, match="refresh_cookie_secure"):
        Settings(_env_file=None)


def test_secret_is_not_exposed_in_repr() -> None:
    assert VALID_SECRET not in repr(Settings(_env_file=None))


def test_validation_errors_do_not_echo_secret_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET_KEY", "leaky-but-short")

    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None)

    assert "leaky-but-short" not in str(caught.value)
