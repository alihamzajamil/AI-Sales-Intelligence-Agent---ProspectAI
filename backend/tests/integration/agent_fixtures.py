"""Shared setup for agent integration tests."""

from dataclasses import dataclass

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.runner import run_agent
from app.core.config import Settings
from app.models import AgentRun, Lead, User
from app.models.enums import AgentRunStatus, LeadStage, Seniority, UserRole
from tests.fakes import ScriptedProvider
from tests.integration.factories import (
    make_company,
    make_lead,
    make_login_user,
    make_playbook,
    make_profile,
)
from tests.outreach_helpers import NEED


@dataclass
class AgentWorld:
    user: User
    leads: list[Lead]


async def build_world(
    session: AsyncSession,
    *,
    role: UserRole = UserRole.MANAGER,
    description: str = f"Industrial manufacturer. {NEED}",
) -> AgentWorld:
    user = await make_login_user(session, role)
    await make_profile(session)
    await make_playbook(session)
    leads = []
    for i, score in enumerate((88, 76, 61, 40)):
        company = await make_company(
            session,
            name=f"Keystone Works {i}",
            industry="Manufacturing",
            country="Germany",
            employee_count=1200,
            employee_range="1001-5000",
            revenue_range="$100M-$500M",
            description=description,
        )
        leads.append(
            await make_lead(
                session,
                company,
                first_name=f"Ada{i}",
                job_title="Financial Controller",
                seniority=Seniority.DIRECTOR,
                department="finance",
                latest_score=score,
                owner_id=user.id,
                stage=LeadStage.NEW,
            )
        )
    # Off-target lead that the search must not return.
    other = await make_company(session, industry="Hospitality", country="Spain")
    await make_lead(session, other, latest_score=99)
    return AgentWorld(user, leads)


def agent_settings(settings: Settings, **overrides: object) -> Settings:
    return settings.model_copy(
        update={"agent_tool_retry_backoff_seconds": 0, "outreach_grounding_retries": 0, **overrides}
    )


async def start_run(
    session: AsyncSession,
    user: User,
    objective: str = "Find finance leaders at German manufacturers with invoice pain.",
) -> AgentRun:
    run = AgentRun(user_id=user.id, objective=objective, status=AgentRunStatus.QUEUED)
    session.add(run)
    await session.flush()
    return run


async def execute(
    session: AsyncSession,
    run: AgentRun,
    settings: Settings,
    provider: ScriptedProvider | None,
    checkpointer: InMemorySaver | None = None,
) -> AgentRunStatus:
    return await run_agent(
        session,
        run.id,
        settings=settings,
        provider=provider,
        checkpointer=checkpointer or InMemorySaver(),
    )


pytestmark = pytest.mark.integration
