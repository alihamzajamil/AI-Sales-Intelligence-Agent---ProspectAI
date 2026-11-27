import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Company, Lead, LeadStageEvent, User
from app.models.enums import LeadStage, StageChangeSource
from tests.integration.factories import login_headers, make_company, make_lead, make_login_user

pytestmark = pytest.mark.integration

SUMMARY = "/api/v1/pipeline/summary"


async def _lead_with_path(
    session: AsyncSession, company: Company, path: list[LeadStage], owner: User | None = None
) -> Lead:
    lead = await make_lead(session, company, stage=path[-1], owner_id=owner.id if owner else None)
    previous = None
    for stage in path:
        session.add(
            LeadStageEvent(
                lead_id=lead.id, from_stage=previous, to_stage=stage, source=StageChangeSource.USER
            )
        )
        previous = stage
    await session.flush()
    return lead


async def test_summary_counts_conversion_and_win_rate(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    company = await make_company(db_session)
    s = LeadStage
    await _lead_with_path(db_session, company, [s.NEW])
    await _lead_with_path(db_session, company, [s.NEW, s.QUALIFIED])
    await _lead_with_path(db_session, company, [s.NEW, s.QUALIFIED, s.CONTACTED, s.LOST])
    # Skipped stages still count as reached: this lead jumped straight to proposal.
    await _lead_with_path(db_session, company, [s.NEW, s.PROPOSAL])
    await _lead_with_path(
        db_session,
        company,
        [s.NEW, s.QUALIFIED, s.CONTACTED, s.MEETING_SCHEDULED, s.PROPOSAL, s.WON],
    )

    body = (await api_client.get(SUMMARY, headers=await login_headers(api_client, rep))).json()

    assert body["total_leads"] == 5
    assert body["open_leads"] == 3
    assert (body["won"], body["lost"], body["win_rate"]) == (1, 1, 0.5)
    counts = {c["stage"]: c["count"] for c in body["stages"]}
    assert counts == {
        "new": 1, "qualified": 1, "contacted": 0, "meeting_scheduled": 0,
        "proposal": 1, "won": 1, "lost": 1,
    }  # fmt: skip
    conversions = {(c["from_stage"], c["to_stage"]): c for c in body["conversions"]}
    new_to_qualified = conversions[("new", "qualified")]
    assert (new_to_qualified["reached_from"], new_to_qualified["reached_to"]) == (5, 4)
    assert new_to_qualified["rate"] == 0.8
    assert conversions[("proposal", "won")]["rate"] == 0.5


async def test_summary_can_be_scoped_to_my_leads(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    company = await make_company(db_session)
    await _lead_with_path(db_session, company, [LeadStage.NEW, LeadStage.WON], owner=rep)
    await _lead_with_path(db_session, company, [LeadStage.NEW])

    body = (
        await api_client.get(
            SUMMARY, params={"mine": True}, headers=await login_headers(api_client, rep)
        )
    ).json()

    assert body["total_leads"] == 1
    assert body["win_rate"] == 1.0


async def test_empty_pipeline_reports_no_rates_instead_of_zero(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)

    body = (await api_client.get(SUMMARY, headers=await login_headers(api_client, rep))).json()

    assert body["total_leads"] == 0
    assert body["win_rate"] is None
    assert all(c["rate"] is None for c in body["conversions"])
