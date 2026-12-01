import uuid

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.errors import LLMUnavailableError
from app.db.seed.catalog import PROMPT_INJECTION_SNIPPETS
from app.models import AuditLog, Lead, OutreachDraft, User
from app.models.enums import DraftStatus, UserRole
from tests.fakes import ScriptedProvider
from tests.integration.factories import (
    login_headers,
    make_company,
    make_lead,
    make_login_user,
    make_playbook,
)
from tests.outreach_helpers import GENERIC_BODY, NEED, draft_json

pytestmark = pytest.mark.integration

DRAFTS = "/api/v1/outreach/drafts"


async def _setup(
    session: AsyncSession, *, description: str = f"A logistics provider. {NEED}"
) -> tuple[User, Lead]:
    rep = await make_login_user(session)
    await make_playbook(session)
    company = await make_company(session, name="BrightPath Freight", description=description)
    lead = await make_lead(session, company, first_name="Ada", owner_id=rep.id)
    return rep, lead


async def _generate(
    client: AsyncClient, headers: dict[str, str], lead: Lead, **body: object
) -> Response:
    return await client.post(DRAFTS, json={"lead_id": str(lead.id), **body}, headers=headers)


async def test_generates_a_grounded_personalised_draft(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    provider = ScriptedProvider([draft_json()])
    app.state.llm_provider = provider
    rep, lead = await _setup(db_session)

    response = await _generate(
        api_client, await login_headers(api_client, rep), lead, tone="consultative"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "draft"
    assert body["version"] == 1
    assert body["tone"] == "consultative"
    assert body["lead"]["company_name"] == "BrightPath Freight"
    assert body["personalization_facts"][0]["source"] == "company.description"
    report = body["grounding_report"]
    assert report["grounded"] and report["personalized"]
    assert report["attempts"] == 1
    assert (body["input_tokens"], body["model"]) == (1000, "scripted-chat")
    # The sender is the signed-in user, taken from our own data, not the record.
    assert rep.full_name in provider.requests[0].messages[1].content
    assert len(provider.requests) == 1


async def test_generic_draft_is_retried_with_feedback(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    generic = draft_json(body=GENERIC_BODY, facts=[("Ada is a finance leader", "lead.job_title")])
    provider = ScriptedProvider([generic, draft_json()])
    app.state.llm_provider = provider
    rep, lead = await _setup(db_session)

    body = (await _generate(api_client, await login_headers(api_client, rep), lead)).json()

    assert len(provider.requests) == 2
    retry_prompt = provider.requests[1].messages[1].content
    assert "A previous draft had these problems" in retry_prompt
    assert "isn't personalised" in retry_prompt
    assert body["grounding_report"]["personalized"] is True
    assert body["grounding_report"]["attempts"] == 2
    assert body["input_tokens"] == 2000  # both attempts are accounted for


async def test_a_draft_that_stays_ungrounded_is_saved_with_its_warnings(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    invented = draft_json(
        body="Hi Ada, congrats on opening 12 new depots! Clients cut AP costs by 40% with us. Sam",
        facts=[("BrightPath opened 12 new depots", "company.description")],
    )
    app.state.llm_provider = ScriptedProvider([invented, invented])
    rep, lead = await _setup(db_session)

    body = (await _generate(api_client, await login_headers(api_client, rep), lead)).json()

    report = body["grounding_report"]
    assert report["grounded"] is False
    assert report["unverified_figures"] == ["12", "40%"]
    assert report["fact_checks"][0]["supported"] is False
    assert any(w.startswith("Unsupported fact") for w in report["warnings"])


@pytest.mark.parametrize(
    ("provider", "status", "code"),
    [
        (None, 503, "llm_not_configured"),
        (ScriptedProvider([LLMUnavailableError("timeout")]), 503, "llm_unavailable"),
        (ScriptedProvider(["no json", "still none"]), 502, "llm_invalid_output"),
    ],
    ids=["not_configured", "outage", "invalid_output"],
)
async def test_no_draft_is_invented_when_the_ai_fails(
    app: FastAPI,
    api_client: AsyncClient,
    db_session: AsyncSession,
    provider: ScriptedProvider | None,
    status: int,
    code: str,
) -> None:
    app.state.llm_provider = provider
    rep, lead = await _setup(db_session)

    response = await _generate(api_client, await login_headers(api_client, rep), lead)

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert await db_session.scalar(select(func.count()).select_from(OutreachDraft)) == 0


async def test_injected_record_text_stays_fenced_and_is_flagged(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    provider = ScriptedProvider([draft_json(injected=True)])
    app.state.llm_provider = provider
    rep, lead = await _setup(db_session, description=f"{NEED} {PROMPT_INJECTION_SNIPPETS[1]}")

    body = (
        await _generate(
            api_client,
            await login_headers(api_client, rep),
            lead,
            product_notes="Mention the NetSuite connector.",
        )
    ).json()

    assert body["grounding_report"]["untrusted_content_flagged"] is True
    system, user = provider.requests[0].messages
    assert PROMPT_INJECTION_SNIPPETS[1] not in system.content
    nonce = system.content.split("<untrusted-data-")[1].split(">")[0]
    assert f'<untrusted-data-{nonce} source="user.product_notes">' in user.content
    assert body["product_notes"] == "Mention the NetSuite connector."


async def test_reps_cannot_write_drafts_for_others_leads(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.llm_provider = ScriptedProvider([draft_json()])
    _, lead = await _setup(db_session)
    outsider = await make_login_user(db_session)

    response = await _generate(api_client, await login_headers(api_client, outsider), lead)

    assert response.status_code == 403


async def test_no_default_playbook_is_a_conflict(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.llm_provider = ScriptedProvider([draft_json()])
    rep = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session), owner_id=rep.id)

    response = await _generate(api_client, await login_headers(api_client, rep), lead)

    assert response.status_code == 409


async def test_regenerate_creates_a_linked_new_version_keeping_settings(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.llm_provider = ScriptedProvider([draft_json(), draft_json(subject="Shorter take")])
    rep, lead = await _setup(db_session)
    headers = await login_headers(api_client, rep)
    first = (
        await _generate(
            api_client, headers, lead, email_type="meeting_request", product_notes="Keep it short."
        )
    ).json()

    second = (
        await api_client.post(
            f"{DRAFTS}/{first['id']}/regenerate", json={"tone": "concise"}, headers=headers
        )
    ).json()

    assert (second["version"], second["parent_id"]) == (2, first["id"])
    assert second["tone"] == "concise"
    assert second["email_type"] == "meeting_request"  # unchanged settings carry over
    assert second["product_notes"] == "Keep it short."
    listing = (
        await api_client.get(DRAFTS, params={"lead_id": str(lead.id)}, headers=headers)
    ).json()
    assert [d["version"] for d in listing["items"]] == [2, 1]


async def test_editing_rechecks_grounding_and_drops_approval(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.llm_provider = ScriptedProvider([draft_json()])
    rep, lead = await _setup(db_session)
    headers = await login_headers(api_client, rep)
    draft = (await _generate(api_client, headers, lead)).json()
    approved = (await api_client.post(f"{DRAFTS}/{draft['id']}/approve", headers=headers)).json()
    assert approved["status"] == "approved" and approved["approved_by_id"] == str(rep.id)

    edited = (
        await api_client.patch(
            f"{DRAFTS}/{draft['id']}",
            json={"body": draft["body"] + "\n\nP.S. We cut AP costs by 70% for peers."},
            headers=headers,
        )
    ).json()

    assert edited["is_user_edited"] is True
    assert edited["status"] == "draft"  # approval covered the old wording
    assert edited["approved_at"] is None
    assert edited["grounding_report"]["unverified_figures"] == ["70%"]
    audit = await db_session.scalar(
        select(AuditLog).where(AuditLog.action == "outreach_draft.updated")
    )
    assert audit is not None and audit.before is not None
    assert audit.before["status"] == "approved"


async def test_approval_rules(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.llm_provider = ScriptedProvider([draft_json()])
    rep, lead = await _setup(db_session)
    headers = await login_headers(api_client, rep)
    draft = (await _generate(api_client, headers, lead)).json()

    assert (
        await api_client.post(f"{DRAFTS}/{draft['id']}/approve", headers=headers)
    ).status_code == 200
    again = await api_client.post(f"{DRAFTS}/{draft['id']}/approve", headers=headers)
    assert again.status_code == 409


async def test_agent_proposals_cannot_be_approved_or_edited_here(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep, lead = await _setup(db_session)
    proposed = OutreachDraft(
        lead_id=lead.id,
        email_type="cold_outreach",
        tone="professional",
        subject="Proposed by the agent",
        body="A draft awaiting human approval in the approval center.",
        status=DraftStatus.PENDING_APPROVAL,
    )
    db_session.add(proposed)
    await db_session.flush()
    headers = await login_headers(api_client, rep)

    approve = await api_client.post(f"{DRAFTS}/{proposed.id}/approve", headers=headers)
    edit = await api_client.patch(
        f"{DRAFTS}/{proposed.id}", json={"subject": "Tweaked"}, headers=headers
    )

    assert approve.status_code == edit.status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"subject": None},
        {"body": "too short"},
        {"subject": "Hi\x00there"},
        {"status": "approved"},
    ],
)
async def test_invalid_edits_are_rejected(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession, payload: dict[str, object]
) -> None:
    app.state.llm_provider = ScriptedProvider([draft_json()])
    rep, lead = await _setup(db_session)
    headers = await login_headers(api_client, rep)
    draft = (await _generate(api_client, headers, lead)).json()

    response = await api_client.patch(f"{DRAFTS}/{draft['id']}", json=payload, headers=headers)

    assert response.status_code == 422


async def test_delete_permissions(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.llm_provider = ScriptedProvider([draft_json()])
    rep, lead = await _setup(db_session)
    draft = (await _generate(api_client, await login_headers(api_client, rep), lead)).json()
    outsider = await make_login_user(db_session)
    manager = await make_login_user(db_session, UserRole.MANAGER)

    denied = await api_client.delete(
        f"{DRAFTS}/{draft['id']}", headers=await login_headers(api_client, outsider)
    )
    allowed = await api_client.delete(
        f"{DRAFTS}/{draft['id']}", headers=await login_headers(api_client, manager)
    )

    assert (denied.status_code, allowed.status_code) == (403, 204)


async def test_unknown_draft_and_lead(api_client: AsyncClient, db_session: AsyncSession) -> None:
    rep, _ = await _setup(db_session)
    headers = await login_headers(api_client, rep)

    assert (await api_client.get(f"{DRAFTS}/{uuid.uuid4()}", headers=headers)).status_code == 404
    missing_lead = await api_client.post(
        DRAFTS, json={"lead_id": str(uuid.uuid4())}, headers=headers
    )
    assert missing_lead.status_code == 422


async def test_list_filters_by_status_and_author(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.llm_provider = ScriptedProvider([draft_json(), draft_json()])
    rep, lead = await _setup(db_session)
    headers = await login_headers(api_client, rep)
    first = (await _generate(api_client, headers, lead)).json()
    await _generate(api_client, headers, lead)
    await api_client.post(f"{DRAFTS}/{first['id']}/approve", headers=headers)

    approved = (await api_client.get(DRAFTS, params={"status": "approved"}, headers=headers)).json()
    mine = (await api_client.get(DRAFTS, params={"mine": True}, headers=headers)).json()

    assert [d["id"] for d in approved["items"]] == [first["id"]]
    assert mine["total"] == 2
