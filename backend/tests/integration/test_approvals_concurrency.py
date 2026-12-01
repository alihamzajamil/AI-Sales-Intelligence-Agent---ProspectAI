"""Approval decisions racing each other on separate connections.

These tests commit for real (the usual rolled-back test transaction can't show lock
contention between two sessions), so they create uniquely named rows and delete them
afterwards.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.errors import ConflictError
from app.models import (
    AgentRun,
    ApprovalRequest,
    AuditLog,
    Company,
    Lead,
    LeadStageEvent,
    User,
)
from app.models.enums import (
    ApprovalStatus,
    DataSource,
    LeadSource,
    LeadStage,
    Seniority,
    UserRole,
)
from app.schemas.approvals import UpdateLeadStatusPayload
from app.services.approvals.executors import ActionExecutor
from app.services.approvals.service import ApprovalService

pytestmark = pytest.mark.integration


@dataclass(frozen=True)
class World:
    managers: tuple[uuid.UUID, uuid.UUID]
    lead_id: uuid.UUID
    request_id: uuid.UUID


@pytest.fixture
async def factory(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(db_engine, expire_on_commit=False)


@pytest.fixture
async def world(factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[World]:
    tag = uuid.uuid4().hex[:8]
    async with factory() as session:
        managers = [
            User(
                email=f"mgr{i}-{tag}@prospectai.example",
                full_name=f"Manager {i}",
                hashed_password="x",
                role=UserRole.MANAGER,
            )
            for i in (1, 2)
        ]
        company = Company(
            name=f"Race Co {tag}",
            domain=f"race-{tag}.example",
            industry="Manufacturing",
            data_source=DataSource.SYNTHETIC,
        )
        session.add_all([*managers, company])
        await session.flush()
        lead = Lead(
            first_name="Race", last_name="Lead", job_title="CFO", seniority=Seniority.C_LEVEL,
            email=f"race-{tag}@race-{tag}.example", company_id=company.id, source=LeadSource.MANUAL,
        )  # fmt: skip
        run = AgentRun(user_id=managers[0].id, objective="Race test")
        session.add_all([lead, run])
        await session.flush()
        request = await ApprovalService(session).propose(
            UpdateLeadStatusPayload(
                lead_id=lead.id, to_stage=LeadStage.QUALIFIED, expected_stage=LeadStage.NEW
            ),
            explanation="Race test.",
            agent_run_id=run.id,
        )
        await session.commit()
        ids = World((managers[0].id, managers[1].id), lead.id, request.id)

    yield ids

    async with factory() as session:
        await session.execute(
            delete(AuditLog).where(
                or_(
                    AuditLog.entity_id.in_([ids.request_id, ids.lead_id]),
                    AuditLog.actor_id.in_(ids.managers),
                )
            )
        )
        await session.execute(delete(ApprovalRequest).where(ApprovalRequest.id == ids.request_id))
        await session.execute(delete(Lead).where(Lead.id == ids.lead_id))
        await session.execute(delete(Company).where(Company.domain == f"race-{tag}.example"))
        await session.execute(delete(AgentRun).where(AgentRun.user_id.in_(ids.managers)))
        await session.execute(delete(User).where(User.id.in_(ids.managers)))
        await session.commit()


async def _decide(
    factory: async_sessionmaker[AsyncSession],
    manager_id: uuid.UUID,
    request_id: uuid.UUID,
    decision: str,
) -> str:
    async with factory() as session:
        user = await session.get(User, manager_id)
        assert user is not None
        service = ApprovalService(session)
        try:
            if decision == "approve":
                await service.approve(user, request_id, None)
            else:
                await service.reject(user, request_id, None)
        except ConflictError:
            return "conflict"
        return decision


async def _final_state(
    factory: async_sessionmaker[AsyncSession], world: World
) -> tuple[ApprovalStatus, LeadStage, int]:
    async with factory() as session:
        status = await session.scalar(
            select(ApprovalRequest.status).where(ApprovalRequest.id == world.request_id)
        )
        stage = await session.scalar(select(Lead.stage).where(Lead.id == world.lead_id))
        events = await session.scalar(
            select(func.count())
            .select_from(LeadStageEvent)
            .where(LeadStageEvent.lead_id == world.lead_id)
        )
    assert status is not None and stage is not None
    return status, stage, events or 0


async def test_two_simultaneous_approvals_execute_exactly_once(
    factory: async_sessionmaker[AsyncSession], world: World
) -> None:
    results = await asyncio.gather(
        _decide(factory, world.managers[0], world.request_id, "approve"),
        _decide(factory, world.managers[1], world.request_id, "approve"),
    )

    assert sorted(results) == ["approve", "conflict"]
    assert await _final_state(factory, world) == (ApprovalStatus.EXECUTED, LeadStage.QUALIFIED, 1)


async def test_approve_and_reject_racing_leave_one_consistent_outcome(
    factory: async_sessionmaker[AsyncSession], world: World
) -> None:
    results = await asyncio.gather(
        _decide(factory, world.managers[0], world.request_id, "approve"),
        _decide(factory, world.managers[1], world.request_id, "reject"),
    )

    assert results.count("conflict") == 1
    status, stage, events = await _final_state(factory, world)
    if "approve" in results:
        assert (status, stage, events) == (ApprovalStatus.EXECUTED, LeadStage.QUALIFIED, 1)
    else:
        assert (status, stage, events) == (ApprovalStatus.REJECTED, LeadStage.NEW, 0)


async def test_an_unexpected_error_leaves_the_request_pending_and_nothing_changed(
    factory: async_sessionmaker[AsyncSession], world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def crash(self: ActionExecutor, payload: object) -> dict[str, object]:
        raise RuntimeError("bug in an executor")

    monkeypatch.setattr(ActionExecutor, "run", crash)

    with pytest.raises(RuntimeError):
        await _decide(factory, world.managers[0], world.request_id, "approve")

    # Not marked failed (that's for expected, domain-level failures): the transaction
    # rolled back entirely, so a fixed system can still execute the request later.
    assert await _final_state(factory, world) == (ApprovalStatus.PENDING_APPROVAL, LeadStage.NEW, 0)
