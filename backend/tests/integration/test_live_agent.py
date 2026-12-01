"""A full agent run against the real configured provider. Skipped without LLM_API_KEY."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.runner import run_agent
from app.ai.provider import OpenAICompatibleProvider
from app.core.config import Settings, get_settings
from app.models import ApprovalRequest
from app.models.enums import AgentRunStatus, ApprovalStatus
from tests.integration.agent_fixtures import agent_settings, build_world, start_run

pytestmark = [
    pytest.mark.integration,
    pytest.mark.live_llm,
    pytest.mark.skipif(not get_settings().llm_configured, reason="LLM_API_KEY is not configured"),
]


async def test_live_research_run(db_session: AsyncSession, settings: Settings) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)
    live = agent_settings(settings, llm_api_key=get_settings().llm_api_key)
    provider = OpenAICompatibleProvider(live)
    try:
        status = await run_agent(
            db_session, run.id, settings=live, provider=provider, checkpointer=InMemorySaver()
        )
    finally:
        await provider.aclose()

    await db_session.refresh(run)
    assert status == AgentRunStatus.COMPLETED, run.error
    result = run.result or {}
    assert result["recommendations"], "the agent should recommend at least one prospect"
    assert result["summary"]["summary"]
    known = {str(lead.id) for lead in world.leads}
    assert {r["lead_id"] for r in result["recommendations"]} <= known
    statuses = set(
        await db_session.scalars(
            select(ApprovalRequest.status).where(ApprovalRequest.agent_run_id == run.id)
        )
    )
    assert statuses <= {ApprovalStatus.PENDING_APPROVAL}  # every proposal awaits a person
