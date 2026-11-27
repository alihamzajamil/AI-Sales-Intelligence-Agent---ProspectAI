"""The database enforces core invariants itself, independent of the service layer."""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ApprovalRequest,
    Company,
    FollowUpTask,
    Lead,
    LeadScore,
    LeadStageEvent,
    ScoringProfile,
)
from app.models.enums import (
    AIStatus,
    ApprovalActionType,
    ApprovalStatus,
    LeadStage,
    Origin,
    Qualification,
    ScoringMethod,
    StageChangeSource,
    UserRole,
)
from tests.integration.factories import make_company, make_lead, make_user

pytestmark = pytest.mark.integration


def _score(lead: Lead, value: int) -> LeadScore:
    return LeadScore(
        lead_id=lead.id,
        profile_version=1,
        profile_snapshot={},
        method=ScoringMethod.RULES,
        score=value,
        qualification=Qualification.LOW,
        breakdown=[],
        reasoning="test",
        recommended_action="none",
        ai_status=AIStatus.NOT_USED,
    )


async def test_lead_email_must_be_unique(db_session: AsyncSession) -> None:
    company = await make_company(db_session)
    await make_lead(db_session, company, email="dup@test.example")

    with pytest.raises(IntegrityError, match="uq_leads_email"):
        await make_lead(db_session, company, email="dup@test.example")


@pytest.mark.parametrize("value", [-1, 101])
async def test_score_must_be_between_0_and_100(db_session: AsyncSession, value: int) -> None:
    lead = await make_lead(db_session, await make_company(db_session))
    db_session.add(_score(lead, value))

    with pytest.raises(IntegrityError, match="ck_lead_scores_score_range"):
        await db_session.flush()


async def test_unknown_enum_value_is_rejected_by_the_database(db_session: AsyncSession) -> None:
    lead = await make_lead(db_session, await make_company(db_session))

    # Raw SQL bypasses the ORM's own enum validation, proving the CHECK constraint works.
    with pytest.raises(IntegrityError, match="ck_leads_lead_stage"):
        await db_session.execute(
            text("UPDATE leads SET stage = 'teleported' WHERE id = :id"), {"id": lead.id}
        )


async def test_only_one_scoring_profile_can_be_active(db_session: AsyncSession) -> None:
    for name in ("Profile A", "Profile B"):
        db_session.add(
            ScoringProfile(name=name, is_active=True, product_description="x", config={})
        )

    with pytest.raises(IntegrityError, match="uq_scoring_profiles_single_active"):
        await db_session.flush()


async def test_decided_approval_requires_a_decider(db_session: AsyncSession) -> None:
    db_session.add(
        ApprovalRequest(
            action_type=ApprovalActionType.UPDATE_LEAD_STATUS,
            status=ApprovalStatus.APPROVED,
            payload={},
            explanation="test",
        )
    )

    with pytest.raises(IntegrityError, match="decided_requests_have_decider"):
        await db_session.flush()


async def test_executed_approval_requires_execution_time(db_session: AsyncSession) -> None:
    manager = await make_user(db_session, UserRole.MANAGER)
    db_session.add(
        ApprovalRequest(
            action_type=ApprovalActionType.UPDATE_LEAD_STATUS,
            status=ApprovalStatus.EXECUTED,
            payload={},
            explanation="test",
            decided_by_id=manager.id,
            decided_at=datetime.now(UTC),
        )
    )

    with pytest.raises(IntegrityError, match="executed_requests_have_timestamp"):
        await db_session.flush()


async def test_company_with_leads_cannot_be_deleted(db_session: AsyncSession) -> None:
    company = await make_company(db_session)
    await make_lead(db_session, company)

    with pytest.raises(IntegrityError, match="fk_leads_company_id_companies"):
        await db_session.execute(text("DELETE FROM companies WHERE id = :id"), {"id": company.id})


async def test_deleting_a_lead_removes_its_dependent_records(db_session: AsyncSession) -> None:
    lead = await make_lead(db_session, await make_company(db_session))
    db_session.add_all(
        [
            _score(lead, 50),
            LeadStageEvent(
                lead_id=lead.id, to_stage=LeadStage.NEW, source=StageChangeSource.SYSTEM
            ),
            FollowUpTask(
                lead_id=lead.id, title="Call", due_date=date.today(), origin=Origin.MANUAL
            ),
        ]
    )
    await db_session.flush()

    await db_session.execute(text("DELETE FROM leads WHERE id = :id"), {"id": lead.id})

    for model in (LeadScore, LeadStageEvent, FollowUpTask):
        remaining = await db_session.scalar(
            select(func.count()).select_from(model).where(model.lead_id == lead.id)
        )
        assert remaining == 0, model.__tablename__


async def test_deleting_an_owner_unassigns_their_leads(db_session: AsyncSession) -> None:
    rep = await make_user(db_session)
    lead = await make_lead(db_session, await make_company(db_session), owner_id=rep.id)

    await db_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": rep.id})

    owner_id = await db_session.scalar(select(Lead.owner_id).where(Lead.id == lead.id))
    assert owner_id is None


async def test_user_with_approval_decisions_cannot_be_deleted(db_session: AsyncSession) -> None:
    manager = await make_user(db_session, UserRole.MANAGER)
    db_session.add(
        ApprovalRequest(
            action_type=ApprovalActionType.ASSIGN_LEAD,
            status=ApprovalStatus.REJECTED,
            payload={},
            explanation="test",
            decided_by_id=manager.id,
            decided_at=datetime.now(UTC),
        )
    )
    await db_session.flush()

    with pytest.raises(IntegrityError, match="fk_approval_requests_decided_by_id_users"):
        await db_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": manager.id})


async def test_embedding_dimension_is_enforced(db_session: AsyncSession) -> None:
    company = await make_company(db_session)

    with pytest.raises(DBAPIError, match="expected 1536 dimensions"):
        await db_session.execute(
            text("UPDATE companies SET embedding = :vec WHERE id = :id"),
            {"vec": "[1,2,3]", "id": company.id},
        )


async def test_full_text_search_vector_is_maintained_by_postgres(
    db_session: AsyncSession,
) -> None:
    await make_company(
        db_session,
        name="Harbor Freight Partners",
        description="Contract warehousing with manual invoice processing.",
    )

    # Different word forms from the description, matched through English stemming.
    matches = await db_session.scalars(
        select(Company.name).where(
            Company.search_vector.op("@@")(func.plainto_tsquery("english", "invoices processed"))
        )
    )
    assert list(matches) == ["Harbor Freight Partners"]
