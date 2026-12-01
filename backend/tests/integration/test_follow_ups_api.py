import uuid
from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog
from app.models.enums import TaskStatus, UserRole
from app.services.follow_ups import today
from tests.integration.factories import (
    login_headers,
    make_company,
    make_lead,
    make_login_user,
    make_task,
)

pytestmark = pytest.mark.integration

TASKS = "/api/v1/follow-ups"


async def test_rep_creates_task_on_own_lead(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    company = await make_company(db_session, name="Acme")
    lead = await make_lead(db_session, company, owner_id=rep.id)
    due = today() + timedelta(days=3)

    response = await api_client.post(
        TASKS,
        json={"lead_id": str(lead.id), "title": "Send case study", "due_date": due.isoformat()},
        headers=await login_headers(api_client, rep),
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["assignee"]["id"] == str(rep.id)
    assert body["priority"] == "medium"
    assert body["status"] == "open"
    assert body["origin"] == "manual"
    assert body["is_overdue"] is False
    assert body["lead"] == {
        "id": str(lead.id),
        "first_name": lead.first_name,
        "last_name": lead.last_name,
        "company_name": "Acme",
    }
    assert await db_session.scalar(select(AuditLog).where(AuditLog.action == "follow_up.created"))


async def test_rep_cannot_add_tasks_to_others_leads(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session))

    response = await api_client.post(
        TASKS,
        json={"lead_id": str(lead.id), "title": "Sneaky", "due_date": today().isoformat()},
        headers=await login_headers(api_client, rep),
    )

    assert response.status_code == 403


async def test_rep_cannot_assign_tasks_to_others(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    colleague = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session), owner_id=rep.id)

    response = await api_client.post(
        TASKS,
        json={
            "lead_id": str(lead.id),
            "title": "Delegate",
            "due_date": today().isoformat(),
            "assignee_id": str(colleague.id),
        },
        headers=await login_headers(api_client, rep),
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    "overrides",
    [
        {"lead_id": str(uuid.uuid4())},
        {"title": ""},
        {"due_date": "next tuesday"},
        {"priority": "whenever"},
        {"unexpected": "field"},
    ],
)
async def test_invalid_task_input_is_rejected(
    api_client: AsyncClient, db_session: AsyncSession, overrides: dict[str, object]
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    lead = await make_lead(db_session, await make_company(db_session))
    payload = {
        "lead_id": str(lead.id),
        "title": "Call",
        "due_date": today().isoformat(),
        **overrides,
    }

    response = await api_client.post(
        TASKS, json=payload, headers=await login_headers(api_client, manager)
    )

    assert response.status_code == 422


async def test_completing_and_reopening_tracks_completion_time(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session), owner_id=rep.id)
    task = await make_task(db_session, lead, rep)
    headers = await login_headers(api_client, rep)

    done = await api_client.patch(f"{TASKS}/{task.id}", json={"status": "done"}, headers=headers)
    assert done.json()["completed_at"] is not None

    reopened = await api_client.patch(
        f"{TASKS}/{task.id}", json={"status": "open"}, headers=headers
    )
    assert reopened.json()["completed_at"] is None


async def test_assignee_can_update_task_on_someone_elses_lead(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session))
    task = await make_task(db_session, lead, rep)

    response = await api_client.patch(
        f"{TASKS}/{task.id}",
        json={"notes": "Called, left voicemail."},
        headers=await login_headers(api_client, rep),
    )

    assert response.status_code == 200


async def test_unrelated_rep_cannot_change_or_delete_task(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    owner = await make_login_user(db_session)
    outsider = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session), owner_id=owner.id)
    task = await make_task(db_session, lead, owner)
    headers = await login_headers(api_client, outsider)

    edit = await api_client.patch(f"{TASKS}/{task.id}", json={"status": "done"}, headers=headers)
    delete = await api_client.delete(f"{TASKS}/{task.id}", headers=headers)

    assert edit.status_code == delete.status_code == 403
    await db_session.refresh(task)
    assert task.status == TaskStatus.OPEN


async def test_list_filters_mine_and_overdue(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    colleague = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session), owner_id=rep.id)
    yesterday = today() - timedelta(days=1)
    overdue = await make_task(db_session, lead, rep, due_date=yesterday)
    await make_task(db_session, lead, rep, due_date=yesterday, status=TaskStatus.DONE)
    await make_task(db_session, lead, rep, due_date=today() + timedelta(days=2))
    await make_task(db_session, lead, colleague, due_date=yesterday)
    headers = await login_headers(api_client, rep)

    mine = await api_client.get(TASKS, params={"mine": True}, headers=headers)
    mine_overdue = await api_client.get(
        TASKS, params={"mine": True, "overdue": True}, headers=headers
    )

    assert mine.json()["total"] == 3
    body = mine_overdue.json()
    assert [t["id"] for t in body["items"]] == [str(overdue.id)]
    assert body["items"][0]["is_overdue"] is True


async def test_manager_deletes_task(api_client: AsyncClient, db_session: AsyncSession) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    lead = await make_lead(db_session, await make_company(db_session))
    task = await make_task(db_session, lead, None)
    headers = await login_headers(api_client, manager)

    assert (await api_client.delete(f"{TASKS}/{task.id}", headers=headers)).status_code == 204
    assert (await api_client.get(TASKS, headers=headers)).json()["total"] == 0
