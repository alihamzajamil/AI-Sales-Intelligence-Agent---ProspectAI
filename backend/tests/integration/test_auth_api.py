from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import REFRESH_COOKIE_NAME
from app.core.config import Settings
from app.core.security import create_access_token
from app.models import AuditLog, RefreshToken, User
from app.models.enums import UserRole
from tests.integration.factories import TEST_PASSWORD, make_login_user

pytestmark = pytest.mark.integration

LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/auth/me"


async def _login(client: AsyncClient, email: str, password: str = TEST_PASSWORD) -> Response:
    return await client.post(LOGIN, json={"email": email, "password": password})


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _refresh_with(client: AsyncClient, refresh_token: str) -> Response:
    # Replace whatever the cookie jar holds with exactly the token under test.
    client.cookies.clear()
    client.cookies.set(REFRESH_COOKIE_NAME, refresh_token)
    return await client.post(REFRESH)


# --- login ---


async def test_login_returns_access_token_and_hardened_refresh_cookie(
    api_client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    user = await make_login_user(db_session)

    response = await _login(api_client, user.email)

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == settings.access_token_ttl_seconds
    assert body["user"]["email"] == user.email
    assert "hashed_password" not in body["user"]
    assert response.headers["cache-control"] == "no-store"

    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{REFRESH_COOKIE_NAME}=")
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Path=/api/v1/auth" in cookie
    assert f"Max-Age={settings.refresh_token_ttl_seconds}" in cookie


async def test_login_email_is_case_insensitive(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_login_user(db_session, email="mixed.case@prospectai.example")

    response = await _login(api_client, "  Mixed.Case@ProspectAI.example ")

    assert response.status_code == 200
    assert response.json()["user"]["id"] == str(user.id)


@pytest.mark.parametrize("scenario", ["wrong_password", "unknown_email", "inactive_user"])
async def test_failed_logins_are_indistinguishable(
    api_client: AsyncClient, db_session: AsyncSession, scenario: str
) -> None:
    active = await make_login_user(db_session)
    inactive = await make_login_user(db_session, is_active=False)
    email, password = {
        "wrong_password": (active.email, "not-the-password"),
        "unknown_email": ("nobody@prospectai.example", TEST_PASSWORD),
        "inactive_user": (inactive.email, TEST_PASSWORD),
    }[scenario]

    response = await _login(api_client, email, password)

    assert response.status_code == 401
    assert response.json()["error"]["message"] == "Invalid email or password."
    assert "set-cookie" not in response.headers


async def test_login_is_rate_limited_per_email(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    app.state.settings = settings.model_copy(update={"login_attempts_per_email": 3})
    user = await make_login_user(db_session)

    for _ in range(3):
        assert (await _login(api_client, user.email, "wrong")).status_code == 401

    # Once the limit is hit even the correct password is refused until the window ends.
    blocked = await _login(api_client, user.email)
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert int(blocked.headers["retry-after"]) > 0


async def test_rate_limit_for_one_email_does_not_block_another(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    app.state.settings = settings.model_copy(update={"login_attempts_per_email": 1})
    victim = await make_login_user(db_session)
    bystander = await make_login_user(db_session)

    await _login(api_client, victim.email, "wrong")
    assert (await _login(api_client, victim.email)).status_code == 429
    assert (await _login(api_client, bystander.email)).status_code == 200


# --- access tokens ---


async def test_me_returns_the_signed_in_user(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_login_user(db_session, UserRole.MANAGER)
    token = (await _login(api_client, user.email)).json()["access_token"]

    response = await api_client.get(ME, headers=_bearer(token))

    assert response.status_code == 200
    assert response.json()["role"] == "manager"


async def test_missing_token_gets_401_with_challenge(api_client: AsyncClient) -> None:
    response = await api_client.get(ME)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "not_authenticated"


@pytest.mark.parametrize("token", ["garbage", "a.b.c", ""])
async def test_malformed_tokens_are_rejected(api_client: AsyncClient, token: str) -> None:
    response = await api_client.get(ME, headers=_bearer(token))
    assert response.status_code == 401


async def test_expired_access_token_is_rejected(
    api_client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    user = await make_login_user(db_session)
    token, _ = create_access_token(
        settings, user_id=user.id, role=user.role, now=datetime.now(UTC) - timedelta(hours=1)
    )

    response = await api_client.get(ME, headers=_bearer(token))

    assert response.status_code == 401
    assert response.json()["error"]["message"] == "Invalid or expired access token."


async def test_refresh_token_cannot_be_used_as_access_token(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_login_user(db_session)
    login = await _login(api_client, user.email)

    response = await api_client.get(ME, headers=_bearer(login.cookies[REFRESH_COOKIE_NAME]))

    assert response.status_code == 401


async def test_deactivated_user_is_locked_out_immediately(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_login_user(db_session)
    token = (await _login(api_client, user.email)).json()["access_token"]

    await db_session.execute(update(User).where(User.id == user.id).values(is_active=False))

    assert (await api_client.get(ME, headers=_bearer(token))).status_code == 401


# --- refresh rotation ---


async def test_refresh_rotates_the_refresh_token(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_login_user(db_session)
    first = (await _login(api_client, user.email)).cookies[REFRESH_COOKIE_NAME]

    response = await _refresh_with(api_client, first)

    assert response.status_code == 200
    second = response.cookies[REFRESH_COOKIE_NAME]
    assert second != first
    assert (await api_client.get(ME, headers=_bearer(response.json()["access_token"]))).is_success


async def test_reusing_a_rotated_refresh_token_ends_the_whole_session(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_login_user(db_session)
    stolen = (await _login(api_client, user.email)).cookies[REFRESH_COOKIE_NAME]
    legitimate = (await _refresh_with(api_client, stolen)).cookies[REFRESH_COOKIE_NAME]

    replay = await _refresh_with(api_client, stolen)
    assert replay.status_code == 401

    # The token issued by the legitimate rotation is revoked too: we can't know which
    # holder is the attacker, so the whole family is ended.
    assert (await _refresh_with(api_client, legitimate)).status_code == 401

    audit = await db_session.scalar(
        select(AuditLog).where(AuditLog.action == "auth.refresh_token_reuse_detected")
    )
    assert audit is not None
    assert audit.entity_id == user.id
    assert audit.after is not None and audit.after["revoked_tokens"] == 1


async def test_refresh_without_cookie_is_rejected(api_client: AsyncClient) -> None:
    response = await api_client.post(REFRESH)
    assert response.status_code == 401


async def test_unknown_refresh_token_is_rejected(api_client: AsyncClient) -> None:
    assert (await _refresh_with(api_client, "made-up-token")).status_code == 401


async def test_expired_refresh_token_is_rejected(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_login_user(db_session)
    token = (await _login(api_client, user.email)).cookies[REFRESH_COOKIE_NAME]
    await db_session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id)
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )

    assert (await _refresh_with(api_client, token)).status_code == 401


async def test_refresh_reflects_role_changes(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_login_user(db_session, UserRole.SALES_REP)
    token = (await _login(api_client, user.email)).cookies[REFRESH_COOKIE_NAME]
    await db_session.execute(update(User).where(User.id == user.id).values(role=UserRole.MANAGER))

    response = await _refresh_with(api_client, token)

    assert response.json()["user"]["role"] == "manager"


# --- logout ---


async def test_logout_revokes_the_session_and_clears_the_cookie(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_login_user(db_session)
    token = (await _login(api_client, user.email)).cookies[REFRESH_COOKIE_NAME]

    api_client.cookies.set(REFRESH_COOKIE_NAME, token)
    response = await api_client.post(LOGOUT)

    assert response.status_code == 204
    assert "Max-Age=0" in response.headers["set-cookie"]
    assert (await _refresh_with(api_client, token)).status_code == 401
    # Logging out is not theft; it must not raise a reuse alarm.
    assert (
        await db_session.scalar(
            select(AuditLog).where(AuditLog.action == "auth.refresh_token_reuse_detected")
        )
    ) is None


async def test_logout_without_a_session_is_harmless(api_client: AsyncClient) -> None:
    assert (await api_client.post(LOGOUT)).status_code == 204
