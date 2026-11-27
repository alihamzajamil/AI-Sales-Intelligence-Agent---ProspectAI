import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Lead, LeadStageEvent
from app.models.enums import LeadStage, UserRole
from tests.integration.factories import login_headers, make_company, make_lead, make_login_user

pytestmark = pytest.mark.integration

BULK = "/api/v1/leads/bulk"


async def _stages(session: AsyncSession, leads: list[Lead]) -> list[LeadStage]:
    rows = await session.scalars(
        select(Lead.stage).where(Lead.id.in_([lead.id for lead in leads])).order_by(Lead.email)
    )
    return list(rows)


async def test_rep_bulk_moves_own_leads_with_history(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    company = await make_company(db_session)
    leads = [await make_lead(db_session, company, owner_id=rep.id) for _ in range(3)]

    response = await api_client.post(
        BULK,
        json={
            "action": "update_stage",
            "stage": "qualified",
            "lead_ids": [str(lead.id) for lead in leads],
        },
        headers=await login_headers(api_client, rep),
    )

    assert response.json() == {"action": "update_stage", "affected": 3}
    assert await _stages(db_session, leads) == [LeadStage.QUALIFIED] * 3
    events = await db_session.scalar(select(func.count()).select_from(LeadStageEvent))
    assert events == 3
    audit = await db_session.scalar(
        select(AuditLog).where(AuditLog.action == "lead.bulk_update_stage")
    )
    assert audit is not None and audit.after is not None and audit.after["affected"] == 3


async def test_one_forbidden_lead_aborts_the_whole_batch(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    company = await make_company(db_session)
    mine = await make_lead(db_session, company, owner_id=rep.id)
    theirs = await make_lead(db_session, company)

    response = await api_client.post(
        BULK,
        json={"action": "update_stage", "stage": "won", "lead_ids": [str(mine.id), str(theirs.id)]},
        headers=await login_headers(api_client, rep),
    )

    assert response.status_code == 403
    assert response.json()["error"]["details"] == {"forbidden_ids": [str(theirs.id)]}
    assert await _stages(db_session, [mine, theirs]) == [LeadStage.NEW, LeadStage.NEW]


async def test_missing_lead_aborts_the_whole_batch(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    lead = await make_lead(db_session, await make_company(db_session))
    ghost = uuid.uuid4()

    response = await api_client.post(
        BULK,
        json={"action": "update_stage", "stage": "won", "lead_ids": [str(lead.id), str(ghost)]},
        headers=await login_headers(api_client, manager),
    )

    assert response.status_code == 404
    assert response.json()["error"]["details"] == {"missing_ids": [str(ghost)]}
    assert await _stages(db_session, [lead]) == [LeadStage.NEW]


async def test_manager_bulk_assigns_and_unassigns(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    rep = await make_login_user(db_session)
    company = await make_company(db_session)
    leads = [await make_lead(db_session, company) for _ in range(2)]
    ids = [str(lead.id) for lead in leads]
    headers = await login_headers(api_client, manager)

    assign = await api_client.post(
        BULK,
        json={"action": "assign_owner", "owner_id": str(rep.id), "lead_ids": ids},
        headers=headers,
    )
    assert assign.json()["affected"] == 2
    assert set(await db_session.scalars(select(Lead.owner_id))) == {rep.id}

    unassign = await api_client.post(
        BULK, json={"action": "assign_owner", "owner_id": None, "lead_ids": ids}, headers=headers
    )
    assert unassign.status_code == 200
    assert set(await db_session.scalars(select(Lead.owner_id))) == {None}


@pytest.mark.parametrize("action", ["assign_owner", "delete"])
async def test_reps_cannot_bulk_assign_or_delete(
    api_client: AsyncClient, db_session: AsyncSession, action: str
) -> None:
    rep = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session), owner_id=rep.id)
    payload: dict[str, object] = {"action": action, "lead_ids": [str(lead.id)]}
    if action == "assign_owner":
        payload["owner_id"] = str(rep.id)

    response = await api_client.post(
        BULK, json=payload, headers=await login_headers(api_client, rep)
    )

    assert response.status_code == 403
    assert await db_session.scalar(select(func.count()).select_from(Lead)) == 1


async def test_manager_bulk_delete(api_client: AsyncClient, db_session: AsyncSession) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    company = await make_company(db_session)
    ids = [str((await make_lead(db_session, company)).id) for _ in range(3)]

    response = await api_client.post(
        BULK,
        json={"action": "delete", "lead_ids": ids},
        headers=await login_headers(api_client, manager),
    )

    assert response.json() == {"action": "delete", "affected": 3}
    assert await db_session.scalar(select(func.count()).select_from(Lead)) == 0


@pytest.mark.parametrize(
    "payload",
    [
        {"action": "update_stage", "stage": "won", "lead_ids": []},
        {"action": "update_stage", "stage": "won", "lead_ids": [str(uuid.uuid4())] * 2},
        {
            "action": "update_stage",
            "stage": "won",
            "lead_ids": [str(uuid.uuid4()) for _ in range(501)],
        },
        {"action": "update_stage", "lead_ids": [str(uuid.uuid4())]},
        {"action": "explode", "lead_ids": [str(uuid.uuid4())]},
    ],
)
async def test_invalid_bulk_requests_are_rejected(
    api_client: AsyncClient, db_session: AsyncSession, payload: dict[str, object]
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)

    response = await api_client.post(
        BULK, json=payload, headers=await login_headers(api_client, manager)
    )

    assert response.status_code == 422
