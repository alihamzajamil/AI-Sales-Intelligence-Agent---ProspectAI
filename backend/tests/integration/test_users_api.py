import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, RefreshToken
from app.models.enums import UserRole
from tests.integration.factories import login_headers, make_login_user

pytestmark = pytest.mark.integration

USERS = "/api/v1/users"


def _new_user(**overrides: object) -> dict[str, object]:
    return {
        "email": f"new-{uuid.uuid4().hex[:8]}@prospectai.example",
        "full_name": "New Hire",
        "password": "a-long-enough-password",
        "role": "sales_rep",
        **overrides,
    }


async def test_listing_users_requires_authentication(api_client: AsyncClient) -> None:
    assert (await api_client.get(USERS)).status_code == 401


async def test_any_role_can_list_active_colleagues(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    inactive = await make_login_user(db_session, is_active=False)

    response = await api_client.get(USERS, headers=await login_headers(api_client, rep))

    assert response.status_code == 200
    ids = {u["id"] for u in response.json()}
    assert str(rep.id) in ids
    assert str(inactive.id) not in ids


@pytest.mark.parametrize("role", [UserRole.SALES_REP, UserRole.MANAGER])
async def test_only_admins_can_create_users(
    api_client: AsyncClient, db_session: AsyncSession, role: UserRole
) -> None:
    user = await make_login_user(db_session, role)

    response = await api_client.post(
        USERS, json=_new_user(), headers=await login_headers(api_client, user)
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"


async def test_admin_creates_user_who_can_then_sign_in(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    admin = await make_login_user(db_session, UserRole.ADMIN)
    payload = _new_user(email="  New.Person@ProspectAI.example ")

    response = await api_client.post(
        USERS, json=payload, headers=await login_headers(api_client, admin)
    )

    assert response.status_code == 201
    assert response.json()["email"] == "new.person@prospectai.example"
    login = await api_client.post(
        "/api/v1/auth/login",
        json={"email": "new.person@prospectai.example", "password": payload["password"]},
    )
    assert login.status_code == 200

    audit = await db_session.scalar(select(AuditLog).where(AuditLog.action == "user.created"))
    assert audit is not None and audit.actor_id == admin.id
    assert audit.after is not None and "hashed_password" not in audit.after
    assert audit.request_id is not None


async def test_duplicate_email_is_a_conflict(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    admin = await make_login_user(db_session, UserRole.ADMIN)
    existing = await make_login_user(db_session)

    response = await api_client.post(
        USERS,
        json=_new_user(email=existing.email.upper()),
        headers=await login_headers(api_client, admin),
    )

    assert response.status_code == 409


@pytest.mark.parametrize(
    "overrides",
    [
        {"password": "Tiny-pw9"},
        {"email": "not-an-email"},
        {"role": "superuser"},
        {"full_name": "   "},
    ],
)
async def test_invalid_user_input_is_rejected(
    api_client: AsyncClient, db_session: AsyncSession, overrides: dict[str, object]
) -> None:
    admin = await make_login_user(db_session, UserRole.ADMIN)

    response = await api_client.post(
        USERS, json=_new_user(**overrides), headers=await login_headers(api_client, admin)
    )

    assert response.status_code == 422
    # Validation errors must never echo submitted values back, passwords least of all.
    assert "Tiny-pw9" not in response.text


async def test_role_change_takes_effect_on_existing_token(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    admin = await make_login_user(db_session, UserRole.ADMIN)
    rep = await make_login_user(db_session)
    rep_headers = await login_headers(api_client, rep)
    assert (await api_client.post(USERS, json=_new_user(), headers=rep_headers)).status_code == 403

    promote = await api_client.patch(
        f"{USERS}/{rep.id}", json={"role": "admin"}, headers=await login_headers(api_client, admin)
    )
    assert promote.status_code == 200

    # Same access token as before: roles are read from the database on every request.
    assert (await api_client.post(USERS, json=_new_user(), headers=rep_headers)).status_code == 201


async def test_deactivation_revokes_sessions_and_access(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    admin = await make_login_user(db_session, UserRole.ADMIN)
    rep = await make_login_user(db_session)
    rep_headers = await login_headers(api_client, rep)

    response = await api_client.patch(
        f"{USERS}/{rep.id}",
        json={"is_active": False},
        headers=await login_headers(api_client, admin),
    )

    assert response.status_code == 200
    assert (await api_client.get("/api/v1/auth/me", headers=rep_headers)).status_code == 401
    live_tokens = await db_session.scalars(
        select(RefreshToken).where(
            RefreshToken.user_id == rep.id, RefreshToken.revoked_at.is_(None)
        )
    )
    assert list(live_tokens) == []

    audit = await db_session.scalar(select(AuditLog).where(AuditLog.action == "user.updated"))
    assert audit is not None
    assert audit.after is not None and audit.after["is_active"] is False
    assert audit.before == {**audit.after, "is_active": True}


@pytest.mark.parametrize("change", [{"role": "sales_rep"}, {"is_active": False}])
async def test_admin_cannot_lock_themselves_out(
    api_client: AsyncClient, db_session: AsyncSession, change: dict[str, object]
) -> None:
    admin = await make_login_user(db_session, UserRole.ADMIN)

    response = await api_client.patch(
        f"{USERS}/{admin.id}", json=change, headers=await login_headers(api_client, admin)
    )

    assert response.status_code == 400
    await db_session.refresh(admin)
    assert admin.role == UserRole.ADMIN and admin.is_active


@pytest.mark.parametrize("body", [{}, {"full_name": None}, {"is_active": None}])
async def test_update_rejects_empty_or_null_changes(
    api_client: AsyncClient, db_session: AsyncSession, body: dict[str, object]
) -> None:
    admin = await make_login_user(db_session, UserRole.ADMIN)
    rep = await make_login_user(db_session)

    response = await api_client.patch(
        f"{USERS}/{rep.id}", json=body, headers=await login_headers(api_client, admin)
    )

    assert response.status_code == 422


async def test_updating_unknown_user_is_404(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    admin = await make_login_user(db_session, UserRole.ADMIN)

    response = await api_client.patch(
        f"{USERS}/{uuid.uuid4()}",
        json={"full_name": "X"},
        headers=await login_headers(api_client, admin),
    )

    assert response.status_code == 404
