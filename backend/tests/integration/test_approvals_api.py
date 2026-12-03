import uuid
from datetime import date, timedelta

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, UnprocessableError
from app.models import ApprovalRequest, FollowUpTask, Lead, LeadStageEvent, OutreachDraft, User
from app.models.enums import (
    DraftStatus,
    LeadStage,
    Origin,
    StageChangeSource,
    UserRole,
)
from app.schemas.approvals import (
    ApproveOutreachDraftPayload,
    AssignLeadPayload,
    CreateFollowUpPayload,
    UpdateLeadStatusPayload,
)
from app.services.approvals.service import ApprovalService
from app.services.leads import LeadService
from tests.integration.factories import (
    login_headers,
    make_agent_run,
    make_company,
    make_lead,
    make_login_user,
)

pytestmark = pytest.mark.integration

APPROVALS = "/api/v1/approvals"


async def _owned_lead(session: AsyncSession, owner: User | None, **overrides: object) -> Lead:
    return await make_lead(
        session, await make_company(session), owner_id=owner.id if owner else None, **overrides
    )


async def _propose_stage(
    session: AsyncSession, lead: Lead, *, by_agent_of: User, to: LeadStage = LeadStage.QUALIFIED
) -> ApprovalRequest:
    run = await make_agent_run(session, by_agent_of)
    request = await ApprovalService(session).propose(
        UpdateLeadStatusPayload(lead_id=lead.id, to_stage=to, expected_stage=lead.stage),
        explanation="Strong fit: target industry, CFO contact, documented AP pain.",
        agent_run_id=run.id,
    )
    await session.flush()
    return request


async def _decide(
    client: AsyncClient,
    user: User,
    request: ApprovalRequest,
    decision: str,
    note: str | None = None,
) -> Response:
    return await client.post(
        f"{APPROVALS}/{request.id}/{decision}",
        json={"note": note},
        headers=await login_headers(client, user),
    )


# --- proposing ---


async def test_proposals_start_pending_and_are_audited(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    lead = await _owned_lead(db_session, None)

    request = await _propose_stage(db_session, lead, by_agent_of=manager)
    detail = (
        await api_client.get(
            f"{APPROVALS}/{request.id}", headers=await login_headers(api_client, manager)
        )
    ).json()

    assert detail["status"] == "pending_approval"
    assert detail["payload"] == {
        "lead_id": str(lead.id),
        "to_stage": "qualified",
        "expected_stage": "new",
    }
    assert detail["explanation"].startswith("Strong fit")
    assert detail["can_decide"] is True
    assert [h["action"] for h in detail["history"]] == ["approval.proposed"]
    assert detail["history"][0]["actor_type"] == "agent"
    await db_session.refresh(lead)
    assert lead.stage == LeadStage.NEW  # nothing happens until a person approves


async def test_identical_pending_proposals_are_not_duplicated(db_session: AsyncSession) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    lead = await _owned_lead(db_session, None)

    first = await _propose_stage(db_session, lead, by_agent_of=manager)
    second = await _propose_stage(db_session, lead, by_agent_of=manager)

    assert first.id == second.id
    assert await db_session.scalar(select(func.count()).select_from(ApprovalRequest)) == 1


async def test_proposals_for_missing_leads_are_refused(db_session: AsyncSession) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)

    with pytest.raises(UnprocessableError):
        await ApprovalService(db_session).propose(
            UpdateLeadStatusPayload(
                lead_id=uuid.uuid4(), to_stage=LeadStage.WON, expected_stage=LeadStage.NEW
            ),
            explanation="x",
            requested_by=manager,
        )


# --- approving ---


async def test_approving_executes_through_the_lead_service(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    lead = await _owned_lead(db_session, None)
    request = await _propose_stage(db_session, lead, by_agent_of=manager)

    response = await _decide(api_client, manager, request, "approve", "Agreed.")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "executed"
    assert body["decided_by_id"] == str(manager.id)
    assert body["decision_note"] == "Agreed."
    assert body["execution_result"] == {
        "ok": True, "lead_id": str(lead.id), "from_stage": "new", "to_stage": "qualified",
    }  # fmt: skip
    assert body["executed_at"] is not None and body["can_decide"] is False
    assert [h["action"] for h in body["history"]] == [
        "approval.proposed",
        "approval.approved",
        "approval.executed",
    ]
    await db_session.refresh(lead)
    assert lead.stage == LeadStage.QUALIFIED
    event = await db_session.scalar(select(LeadStageEvent).where(LeadStageEvent.lead_id == lead.id))
    assert event is not None
    assert (event.source, event.changed_by_id) == (StageChangeSource.APPROVED_ACTION, manager.id)


async def test_a_rejected_action_can_never_be_executed(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    lead = await _owned_lead(db_session, None)
    request = await _propose_stage(db_session, lead, by_agent_of=manager)

    rejected = await _decide(api_client, manager, request, "reject", "Not yet.")
    approve_after = await _decide(api_client, manager, request, "approve")
    reject_again = await _decide(api_client, manager, request, "reject")

    assert rejected.json()["status"] == "rejected"
    assert approve_after.status_code == reject_again.status_code == 409
    assert approve_after.json()["error"]["details"] == {"status": "rejected"}
    await db_session.refresh(lead)
    assert lead.stage == LeadStage.NEW
    assert await db_session.scalar(select(func.count()).select_from(LeadStageEvent)) == 0


async def test_an_executed_action_cannot_run_twice(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    lead = await _owned_lead(db_session, None)
    request = await _propose_stage(db_session, lead, by_agent_of=manager)

    await _decide(api_client, manager, request, "approve")
    second = await _decide(api_client, manager, request, "approve")

    assert second.status_code == 409
    assert await db_session.scalar(select(func.count()).select_from(LeadStageEvent)) == 1


async def test_stale_proposals_fail_instead_of_overwriting_newer_changes(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    lead = await _owned_lead(db_session, None)
    request = await _propose_stage(db_session, lead, by_agent_of=manager)
    # A person moves the lead after the agent proposed qualifying it.
    await LeadService(db_session).move_stage(manager, lead.id, LeadStage.LOST)
    await db_session.flush()

    body = (await _decide(api_client, manager, request, "approve")).json()

    assert body["status"] == "failed"
    assert body["execution_result"]["ok"] is False
    assert body["execution_result"]["error"] == "conflict"
    assert body["execution_result"]["details"] == {"current_stage": "lost"}
    await db_session.refresh(lead)
    assert lead.stage == LeadStage.LOST
    # Failed is final too.
    assert (await _decide(api_client, manager, request, "approve")).status_code == 409


async def test_a_failure_part_way_through_rolls_back_partial_changes(
    api_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    lead = await _owned_lead(db_session, None)
    request = await _propose_stage(db_session, lead, by_agent_of=manager)
    original = LeadService.move_stage

    async def move_then_fail(self: LeadService, *args: object, **kwargs: object) -> Lead:
        await original(self, *args, **kwargs)  # type: ignore[arg-type]
        await db_session.flush()
        raise ConflictError("Simulated failure after the stage was written.")

    monkeypatch.setattr(LeadService, "move_stage", move_then_fail)

    body = (await _decide(api_client, manager, request, "approve")).json()

    assert body["status"] == "failed"
    assert "Simulated failure" in body["execution_result"]["message"]
    stage = await db_session.scalar(select(Lead.stage).where(Lead.id == lead.id))
    assert stage == LeadStage.NEW  # the savepoint undid the half-done change
    assert await db_session.scalar(select(func.count()).select_from(LeadStageEvent)) == 0


async def test_a_corrupted_stored_payload_is_refused(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    lead = await _owned_lead(db_session, None)
    request = await _propose_stage(db_session, lead, by_agent_of=manager)
    await db_session.execute(
        text("UPDATE approval_requests SET payload = CAST(:payload AS jsonb) WHERE id = :id"),
        {"payload": '{"lead_id": "x", "sql": "DROP"}', "id": request.id},
    )

    response = await _decide(api_client, manager, request, "approve")

    assert response.status_code == 422
    assert (await _decide(api_client, manager, request, "reject")).json()["status"] == "rejected"


# --- who may decide ---


async def test_reps_decide_only_single_lead_actions_on_their_own_leads(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    colleague = await make_login_user(db_session)
    mine = await _owned_lead(db_session, rep)
    theirs = await _owned_lead(db_session, colleague)
    own_request = await _propose_stage(db_session, mine, by_agent_of=rep)
    other_request = await _propose_stage(db_session, theirs, by_agent_of=colleague)
    reassign = await ApprovalService(db_session).propose(
        AssignLeadPayload(lead_id=mine.id, owner_id=colleague.id, expected_owner_id=rep.id),
        explanation="Colleague covers this territory.",
        requested_by=rep,
    )
    await db_session.flush()

    listing = (await api_client.get(APPROVALS, headers=await login_headers(api_client, rep))).json()
    can_decide = {item["id"]: item["can_decide"] for item in listing["items"]}

    assert can_decide == {
        str(own_request.id): True,
        str(other_request.id): False,
        str(reassign.id): False,
    }
    assert (await _decide(api_client, rep, other_request, "approve")).status_code == 403
    assert (await _decide(api_client, rep, reassign, "approve")).status_code == 403
    assert (await _decide(api_client, rep, own_request, "approve")).json()["status"] == "executed"


# --- each action type ---


async def test_agent_follow_up_proposal_creates_a_task_for_the_approver(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    lead = await _owned_lead(db_session, rep)
    run = await make_agent_run(db_session, rep)
    request = await ApprovalService(db_session).propose(
        CreateFollowUpPayload(
            lead_id=lead.id, title="Send case study", due_date=date.today() + timedelta(days=2)
        ),
        explanation="Lead asked about ERP integrations.",
        agent_run_id=run.id,
    )
    await db_session.flush()

    body = (await _decide(api_client, rep, request, "approve")).json()

    task = await db_session.get(FollowUpTask, uuid.UUID(body["execution_result"]["task_id"]))
    assert task is not None
    assert (task.title, task.assignee_id, task.origin) == ("Send case study", rep.id, Origin.AGENT)


async def test_manager_approves_reassignment_and_stale_owner_fails(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    rep = await make_login_user(db_session)
    lead = await _owned_lead(db_session, None)
    service = ApprovalService(db_session)
    assign = await service.propose(
        AssignLeadPayload(lead_id=lead.id, owner_id=rep.id, expected_owner_id=None),
        explanation="Rep covers this region.",
        requested_by=manager,
    )
    await db_session.flush()

    assert (await _decide(api_client, manager, assign, "approve")).json()["status"] == "executed"
    await db_session.refresh(lead)
    assert lead.owner_id == rep.id

    stale = await service.propose(
        AssignLeadPayload(lead_id=lead.id, owner_id=manager.id, expected_owner_id=None),
        explanation="Proposed before the last reassignment.",
        requested_by=manager,
    )
    await db_session.flush()
    assert (await _decide(api_client, manager, stale, "approve")).json()["status"] == "failed"


async def _pending_draft(session: AsyncSession, lead: Lead) -> OutreachDraft:
    draft = OutreachDraft(
        lead_id=lead.id,
        email_type="cold_outreach",
        tone="professional",
        subject="Agent-written draft",
        body="A draft proposed by the agent, waiting for a human decision.",
        status=DraftStatus.PENDING_APPROVAL,
    )
    session.add(draft)
    await session.flush()
    return draft


@pytest.mark.parametrize(
    ("decision", "draft_status"),
    [("approve", DraftStatus.APPROVED), ("reject", DraftStatus.REJECTED)],
)
async def test_draft_proposals_approve_or_reject_the_draft(
    api_client: AsyncClient, db_session: AsyncSession, decision: str, draft_status: DraftStatus
) -> None:
    rep = await make_login_user(db_session)
    lead = await _owned_lead(db_session, rep)
    draft = await _pending_draft(db_session, lead)
    run = await make_agent_run(db_session, rep)
    request = await ApprovalService(db_session).propose(
        ApproveOutreachDraftPayload(draft_id=draft.id),
        explanation="Grounded draft.",
        agent_run_id=run.id,
    )
    await db_session.flush()

    await _decide(api_client, rep, request, decision)

    await db_session.refresh(draft)
    assert draft.status == draft_status
    if draft_status == DraftStatus.APPROVED:
        assert draft.approved_by_id == rep.id


async def test_bulk_qualify_proposal_and_partial_skip(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    company = await make_company(db_session)
    strong = [await make_lead(db_session, company, latest_score=score) for score in (92, 81)]
    await make_lead(db_session, company, latest_score=40)  # below the bar
    await make_lead(db_session, company, latest_score=95, stage=LeadStage.CONTACTED)  # not new
    headers = await login_headers(api_client, manager)

    proposal = await api_client.post(
        f"{APPROVALS}/proposals/bulk-qualify", json={"min_score": 70}, headers=headers
    )
    assert proposal.status_code == 201, proposal.text
    body = proposal.json()
    assert body["action_type"] == "bulk_qualify"
    assert [i["lead_id"] for i in body["payload"]["items"]] == [str(lead.id) for lead in strong]
    # The approver sees who each item is, in payload order.
    assert [(r["id"], r["last_name"], r["company_name"]) for r in body["item_leads"]] == [
        (str(lead.id), lead.last_name, company.name) for lead in strong
    ]

    # One lead is worked by hand before the proposal is approved.
    await LeadService(db_session).move_stage(manager, strong[1].id, LeadStage.CONTACTED)
    await db_session.flush()
    result = (
        await api_client.post(f"{APPROVALS}/{body['id']}/approve", json={}, headers=headers)
    ).json()

    assert result["status"] == "executed"
    assert result["execution_result"]["moved"] == [str(strong[0].id)]
    assert result["execution_result"]["skipped"] == [
        {"lead_id": str(strong[1].id), "reason": "now contacted"}
    ]
    # Names are read live: the item lists the leads' current stages.
    assert [r["stage"] for r in result["item_leads"]] == ["qualified", "contacted"]


async def test_bulk_qualify_needs_eligible_leads_and_a_manager(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    rep = await make_login_user(db_session)

    none = await api_client.post(
        f"{APPROVALS}/proposals/bulk-qualify",
        json={},
        headers=await login_headers(api_client, manager),
    )
    forbidden = await api_client.post(
        f"{APPROVALS}/proposals/bulk-qualify", json={}, headers=await login_headers(api_client, rep)
    )

    assert (none.status_code, forbidden.status_code) == (422, 403)


# --- listing and audit ---


async def test_list_filters_and_audit_log_access(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    rep = await make_login_user(db_session)
    first = await _propose_stage(
        db_session, await _owned_lead(db_session, None), by_agent_of=manager
    )
    await _propose_stage(db_session, await _owned_lead(db_session, None), by_agent_of=manager)
    await _decide(api_client, manager, first, "reject")
    headers = await login_headers(api_client, manager)

    pending = (
        await api_client.get(APPROVALS, params={"status": "pending_approval"}, headers=headers)
    ).json()
    audit = (
        await api_client.get("/api/v1/audit-logs", params={"action": "approval."}, headers=headers)
    ).json()
    audit_as_rep = await api_client.get(
        "/api/v1/audit-logs", headers=await login_headers(api_client, rep)
    )

    assert pending["total"] == 1
    assert {e["action"] for e in audit["items"]} == {"approval.proposed", "approval.rejected"}
    assert audit_as_rep.status_code == 403


async def test_unknown_request_is_404(api_client: AsyncClient, db_session: AsyncSession) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    response = await api_client.post(
        f"{APPROVALS}/{uuid.uuid4()}/approve",
        json={},
        headers=await login_headers(api_client, manager),
    )
    assert response.status_code == 404
