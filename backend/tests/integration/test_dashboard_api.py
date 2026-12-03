from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ApprovalRequest, Lead, LeadScore, OutreachDraft
from app.models.enums import (
    AgentRunStatus,
    AIStatus,
    ApprovalActionType,
    DraftStatus,
    Qualification,
    ScoringMethod,
    TaskStatus,
)
from tests.integration.factories import (
    login_headers,
    make_agent_run,
    make_company,
    make_lead,
    make_login_user,
    make_task,
)

pytestmark = pytest.mark.integration

SUMMARY = "/api/v1/dashboard/summary"


def _score(
    lead: Lead, value: int, qualification: Qualification, method: ScoringMethod
) -> LeadScore:
    return LeadScore(
        lead_id=lead.id,
        profile_version=1,
        profile_snapshot={},
        method=method,
        score=value,
        qualification=qualification,
        breakdown=[],
        reasoning="test",
        recommended_action="none",
        ai_status=AIStatus.OK if method != ScoringMethod.RULES else AIStatus.NOT_USED,
    )


async def test_summary_reports_lead_task_and_ai_counts(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    company = await make_company(db_session, name="Northwind")
    high = await make_lead(
        db_session, company, latest_score=90, latest_qualification=Qualification.HIGH
    )
    await make_lead(db_session, company, latest_score=50, latest_qualification=Qualification.MEDIUM)
    await make_lead(db_session, company)  # never scored
    await make_task(db_session, high, rep, due_date=date.today() - timedelta(days=2))
    await make_task(db_session, high, rep, due_date=date.today() + timedelta(days=2))
    await make_task(db_session, high, rep, status=TaskStatus.DONE)
    run = await make_agent_run(db_session, rep)
    db_session.add_all(
        [
            OutreachDraft(
                lead_id=high.id,
                email_type="cold_outreach",
                tone="professional",
                subject="Closing the books faster at Northwind",
                body="Body",
                status=DraftStatus.PENDING_APPROVAL,
                agent_run_id=run.id,
            ),
            ApprovalRequest(
                action_type=ApprovalActionType.CREATE_FOLLOW_UP,
                payload={},
                explanation="Agent suggests a follow-up.",
                lead_id=high.id,
                agent_run_id=run.id,
            ),
            _score(high, 90, Qualification.HIGH, ScoringMethod.HYBRID),
        ]
    )
    await db_session.flush()

    response = await api_client.get(SUMMARY, headers=await login_headers(api_client, rep))

    assert response.status_code == 200
    body = response.json()
    assert (body["total_leads"], body["scored_leads"], body["qualified_leads"]) == (3, 2, 1)
    assert body["average_score"] == 70.0
    assert body["qualification"] == {"high": 1, "medium": 1, "low": 0, "unscored": 1}
    assert (body["open_follow_ups"], body["overdue_follow_ups"]) == (2, 1)
    assert (body["outreach_drafts"], body["pending_approvals"]) == (1, 1)
    assert body["active_agent_runs"] == 1  # the run is still queued
    kinds = {item["kind"] for item in body["recent_ai_activity"]}
    assert kinds == {"agent_run", "lead_score", "outreach_draft", "approval_request"}
    draft = next(i for i in body["recent_ai_activity"] if i["kind"] == "outreach_draft")
    assert draft["lead"]["company_name"] == "Northwind"
    assert draft["agent_run_id"] == str(run.id)


async def test_rules_scores_and_human_requests_are_not_ai_activity(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session))
    db_session.add_all(
        [
            _score(lead, 40, Qualification.LOW, ScoringMethod.RULES),
            ApprovalRequest(
                action_type=ApprovalActionType.BULK_QUALIFY,
                payload={},
                explanation="Requested by a manager.",
                requested_by_user_id=rep.id,
            ),
        ]
    )
    await db_session.flush()

    body = (await api_client.get(SUMMARY, headers=await login_headers(api_client, rep))).json()

    assert body["recent_ai_activity"] == []
    assert body["pending_approvals"] == 1


async def test_empty_database_reports_no_average_instead_of_zero(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    run = await make_agent_run(db_session, rep)
    run.status = AgentRunStatus.COMPLETED
    await db_session.flush()

    body = (await api_client.get(SUMMARY, headers=await login_headers(api_client, rep))).json()

    assert body["total_leads"] == 0
    assert body["average_score"] is None
    assert body["active_agent_runs"] == 0


async def test_summary_requires_authentication(api_client: AsyncClient) -> None:
    response = await api_client.get(SUMMARY)

    assert response.status_code == 401
