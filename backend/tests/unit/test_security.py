import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.security import (
    InvalidTokenError,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_refresh_token,
)
from app.models.enums import UserRole


def _token(settings: Settings, **claim_overrides: object) -> str:
    """Build a token by hand so individual claims can be broken."""
    now = datetime.now(UTC)
    claims: dict[str, object] = {
        "sub": str(uuid.uuid4()),
        "role": "admin",
        "type": "access",
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": now,
        "exp": now + timedelta(minutes=5),
        **claim_overrides,
    }
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, settings.jwt_secret_key.get_secret_value(), "HS256")


def test_access_token_round_trip(settings: Settings) -> None:
    user_id = uuid.uuid4()
    token, expires_at = create_access_token(settings, user_id=user_id, role=UserRole.MANAGER)

    claims = decode_access_token(settings, token)

    assert claims.user_id == user_id
    assert claims.role == UserRole.MANAGER
    assert claims.expires_at == expires_at.replace(microsecond=0)


def test_expired_token_is_rejected(settings: Settings) -> None:
    long_ago = datetime.now(UTC) - timedelta(hours=2)
    token, _ = create_access_token(
        settings, user_id=uuid.uuid4(), role=UserRole.ADMIN, now=long_ago
    )

    with pytest.raises(InvalidTokenError, match="expired"):
        decode_access_token(settings, token)


def test_token_signed_with_another_secret_is_rejected(settings: Settings) -> None:
    other = settings.model_copy(update={"jwt_secret_key": SecretStr("y" * 48)})
    token, _ = create_access_token(other, user_id=uuid.uuid4(), role=UserRole.ADMIN)

    with pytest.raises(InvalidTokenError, match="Signature"):
        decode_access_token(settings, token)


def test_unsigned_alg_none_token_is_rejected(settings: Settings) -> None:
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "role": "admin", "type": "access"}, key=None, algorithm="none"
    )

    with pytest.raises(InvalidTokenError):
        decode_access_token(settings, token)


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"aud": "some-other-api"}, "(?i)audience"),
        ({"iss": "someone-else"}, "(?i)issuer"),
        ({"type": None}, "type"),
        ({"type": "refresh"}, "Not an access token"),
        ({"role": "superuser"}, "superuser"),
        ({"sub": "not-a-uuid"}, "(?i)uuid"),
    ],
)
def test_tokens_with_wrong_claims_are_rejected(
    settings: Settings, overrides: dict[str, object], reason: str
) -> None:
    with pytest.raises(InvalidTokenError, match=reason):
        decode_access_token(settings, _token(settings, **overrides))


def test_garbage_is_rejected(settings: Settings) -> None:
    with pytest.raises(InvalidTokenError):
        decode_access_token(settings, "not.a.jwt")


def test_refresh_tokens_are_random_and_hash_deterministically() -> None:
    first, second = generate_refresh_token(), generate_refresh_token()

    assert first != second
    assert len(first) >= 64
    assert hash_refresh_token(first) == hash_refresh_token(first)
    assert hash_refresh_token(first) != hash_refresh_token(second)
    assert first not in hash_refresh_token(first)
