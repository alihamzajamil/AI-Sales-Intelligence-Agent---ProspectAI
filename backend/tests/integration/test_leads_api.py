import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Lead, LeadStageEvent
from app.models.enums import LeadStage, UserRole
from tests.integration.factories import (
    login_headers,
    make_company,
    make_lead,
    make_login_user,
    make_task,
)

pytestmark = pytest.mark.integration

LEADS = "/api/v1/leads"


def _new_lead(company_id: uuid.UUID, **overrides: object) -> dict[str, object]:
    return {
        "first_name": "Grace",
        "last_name": "Hopper",
        "job_title": "VP of Finance",
        "email": f"grace-{uuid.uuid4().hex[:6]}@acme.example",
        "company_id": str(company_id),
        **overrides,
    }


# --- listing ---


async def test_list_includes_company_and_owner_summaries(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    company = await make_company(db_session, industry="Manufacturing", country="Germany")
    await make_lead(db_session, company, owner_id=rep.id)

    body = (await api_client.get(LEADS, headers=await login_headers(api_client, rep))).json()

    assert body["total"] == 1
    item = body["items"][0]
    assert item["company"]["industry"] == "Manufacturing"
    assert item["company"]["country"] == "Germany"
    assert item["owner"] == {"id": str(rep.id), "full_name": rep.full_name}


async def test_search_requires_every_word_to_match(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    acme = await make_company(db_session, name="Acme Logistics")
    other = await make_company(db_session, name="Globex")
    await make_lead(db_session, acme, first_name="Ada", job_title="Controller")
    await make_lead(db_session, other, first_name="Ada", job_title="Engineer")
    headers = await login_headers(api_client, rep)

    one = await api_client.get(LEADS, params={"q": "ada acme"}, headers=headers)
    both = await api_client.get(LEADS, params={"q": "ada"}, headers=headers)

    assert one.json()["total"] == 1
    assert both.json()["total"] == 2


async def test_search_treats_wildcards_literally(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    await make_lead(db_session, await make_company(db_session))

    response = await api_client.get(
        LEADS, params={"q": "%"}, headers=await login_headers(api_client, rep)
    )

    assert response.status_code == 200
    assert response.json()["total"] == 0


async def test_filters_by_stage_owner_and_industry(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    manufacturing = await make_company(db_session, industry="Manufacturing")
    retail = await make_company(db_session, industry="Retail")
    match = await make_lead(db_session, manufacturing, owner_id=rep.id, stage=LeadStage.CONTACTED)
    await make_lead(db_session, manufacturing, owner_id=rep.id, stage=LeadStage.NEW)
    await make_lead(db_session, retail, owner_id=rep.id, stage=LeadStage.CONTACTED)
    await make_lead(db_session, manufacturing, stage=LeadStage.CONTACTED)  # unassigned
    headers = await login_headers(api_client, rep)

    response = await api_client.get(
        LEADS,
        params={
            "stage": ["contacted", "proposal"],
            "owner_id": str(rep.id),
            "industry": "Manufacturing",
        },
        headers=headers,
    )
    unassigned = await api_client.get(LEADS, params={"unassigned": True}, headers=headers)

    assert [i["id"] for i in response.json()["items"]] == [str(match.id)]
    assert unassigned.json()["total"] == 1


async def test_sort_by_score_puts_unscored_leads_last(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    company = await make_company(db_session)
    low = await make_lead(db_session, company, latest_score=20)
    high = await make_lead(db_session, company, latest_score=90)
    unscored = await make_lead(db_session, company)

    body = (
        await api_client.get(
            LEADS, params={"sort": "-latest_score"}, headers=await login_headers(api_client, rep)
        )
    ).json()

    assert [i["id"] for i in body["items"]] == [str(high.id), str(low.id), str(unscored.id)]


# --- create ---


async def test_rep_creates_lead_owned_by_themselves(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    company = await make_company(db_session)

    response = await api_client.post(
        LEADS, json=_new_lead(company.id), headers=await login_headers(api_client, rep)
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["owner"]["id"] == str(rep.id)
    assert body["seniority"] == "vp"  # inferred from "VP of Finance"
    assert body["stage"] == "new"
    assert body["company"]["id"] == str(company.id)
    assert [e["to_stage"] for e in body["stage_history"]] == ["new"]


async def test_creating_a_lead_mid_funnel_records_the_move(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    company = await make_company(db_session)

    body = (
        await api_client.post(
            LEADS,
            json=_new_lead(company.id, stage="contacted"),
            headers=await login_headers(api_client, rep),
        )
    ).json()

    assert body["stage"] == "contacted"
    assert [(e["from_stage"], e["to_stage"]) for e in body["stage_history"]] == [
        (None, "new"),
        ("new", "contacted"),
    ]
    assert body["last_contacted_at"] is not None


async def test_rep_cannot_create_lead_for_someone_else(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    colleague = await make_login_user(db_session)
    company = await make_company(db_session)

    response = await api_client.post(
        LEADS,
        json=_new_lead(company.id, owner_id=str(colleague.id)),
        headers=await login_headers(api_client, rep),
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    ("overrides", "status"),
    [
        ({"company_id": str(uuid.uuid4())}, 422),
        ({"email": "not-an-email"}, 422),
        ({"first_name": ""}, 422),
        ({"linkedin_url": "https://evil.example/in/x"}, 422),
        ({"stage": "teleported"}, 422),
        ({"notes": "hi\x00there"}, 422),
    ],
)
async def test_invalid_lead_input_is_rejected(
    api_client: AsyncClient, db_session: AsyncSession, overrides: dict[str, object], status: int
) -> None:
    rep = await make_login_user(db_session)
    company = await make_company(db_session)

    response = await api_client.post(
        LEADS,
        json={**_new_lead(company.id), **overrides},
        headers=await login_headers(api_client, rep),
    )

    assert response.status_code == status


async def test_duplicate_lead_email_is_a_conflict(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    company = await make_company(db_session)
    existing = await make_lead(db_session, company)

    response = await api_client.post(
        LEADS,
        json=_new_lead(company.id, email=existing.email.upper()),
        headers=await login_headers(api_client, rep),
    )

    assert response.status_code == 409


async def test_inactive_owner_is_rejected(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    gone = await make_login_user(db_session, is_active=False)
    company = await make_company(db_session)

    response = await api_client.post(
        LEADS,
        json=_new_lead(company.id, owner_id=str(gone.id)),
        headers=await login_headers(api_client, manager),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_reference"


# --- update ---


async def test_rep_edits_own_lead_and_change_is_audited(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session), owner_id=rep.id)

    response = await api_client.patch(
        f"{LEADS}/{lead.id}",
        json={"job_title": "Chief Financial Officer", "notes": "Budget owner."},
        headers=await login_headers(api_client, rep),
    )

    assert response.status_code == 200
    assert response.json()["seniority"] == "c_level"  # re-inferred from the new title
    audit = await db_session.scalar(select(AuditLog).where(AuditLog.action == "lead.updated"))
    assert audit is not None and audit.before is not None and audit.after is not None
    assert audit.before["job_title"] == "Financial Controller"
    assert audit.after["job_title"] == "Chief Financial Officer"


async def test_rep_cannot_edit_someone_elses_lead(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    colleague = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session), owner_id=colleague.id)

    response = await api_client.patch(
        f"{LEADS}/{lead.id}",
        json={"notes": "mine now"},
        headers=await login_headers(api_client, rep),
    )

    assert response.status_code == 403


async def test_rep_cannot_reassign_even_their_own_lead(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    colleague = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session), owner_id=rep.id)

    response = await api_client.patch(
        f"{LEADS}/{lead.id}",
        json={"owner_id": str(colleague.id)},
        headers=await login_headers(api_client, rep),
    )

    assert response.status_code == 403


async def test_manager_reassigns_lead(api_client: AsyncClient, db_session: AsyncSession) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    rep = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session))

    response = await api_client.patch(
        f"{LEADS}/{lead.id}",
        json={"owner_id": str(rep.id)},
        headers=await login_headers(api_client, manager),
    )

    assert response.status_code == 200
    assert response.json()["owner"]["id"] == str(rep.id)


@pytest.mark.parametrize("body", [{}, {"email": None}, {"stage": "won"}])
async def test_update_rejects_empty_null_or_stage_changes(
    api_client: AsyncClient, db_session: AsyncSession, body: dict[str, object]
) -> None:
    rep = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session), owner_id=rep.id)

    response = await api_client.patch(
        f"{LEADS}/{lead.id}", json=body, headers=await login_headers(api_client, rep)
    )

    assert response.status_code == 422
    await db_session.refresh(lead)
    assert lead.stage == LeadStage.NEW


# --- stage changes ---


async def test_stage_change_records_history_and_audit(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session), owner_id=rep.id)

    response = await api_client.post(
        f"{LEADS}/{lead.id}/stage",
        json={"stage": "meeting_scheduled"},
        headers=await login_headers(api_client, rep),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["stage"] == "meeting_scheduled"
    assert body["stage_history"][-1]["from_stage"] == "new"
    assert body["stage_history"][-1]["changed_by_id"] == str(rep.id)
    assert await db_session.scalar(select(AuditLog).where(AuditLog.action == "lead.stage_changed"))


async def test_moving_to_the_same_stage_is_a_no_op(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session), owner_id=rep.id)

    response = await api_client.post(
        f"{LEADS}/{lead.id}/stage",
        json={"stage": "new"},
        headers=await login_headers(api_client, rep),
    )

    assert response.status_code == 200
    events = await db_session.scalar(
        select(func.count()).select_from(LeadStageEvent).where(LeadStageEvent.lead_id == lead.id)
    )
    assert events == 0


async def test_rep_cannot_move_someone_elses_lead(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session))

    response = await api_client.post(
        f"{LEADS}/{lead.id}/stage",
        json={"stage": "won"},
        headers=await login_headers(api_client, rep),
    )

    assert response.status_code == 403
    await db_session.refresh(lead)
    assert lead.stage == LeadStage.NEW


# --- delete ---


async def test_rep_cannot_delete_leads(api_client: AsyncClient, db_session: AsyncSession) -> None:
    rep = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session), owner_id=rep.id)

    response = await api_client.delete(
        f"{LEADS}/{lead.id}", headers=await login_headers(api_client, rep)
    )

    assert response.status_code == 403


async def test_manager_delete_removes_lead_and_its_tasks(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    lead = await make_lead(db_session, await make_company(db_session))
    await make_task(db_session, lead, manager)
    headers = await login_headers(api_client, manager)

    assert (await api_client.delete(f"{LEADS}/{lead.id}", headers=headers)).status_code == 204
    assert (await api_client.get(f"{LEADS}/{lead.id}", headers=headers)).status_code == 404
    assert await db_session.scalar(select(func.count()).select_from(Lead)) == 0
    audit = await db_session.scalar(select(AuditLog).where(AuditLog.action == "lead.deleted"))
    assert audit is not None and audit.before is not None
    assert audit.before["email"] == lead.email
