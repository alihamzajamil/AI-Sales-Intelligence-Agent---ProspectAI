import asyncio
import json
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.nodes import AgentNodes
from app.agents.state import AgentState
from app.ai.errors import LLMUnavailableError
from app.ai.provider import CompletionRequest
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.db.seed.catalog import PROMPT_INJECTION_SNIPPETS
from app.models import (
    AgentRun,
    AgentTraceStep,
    ApprovalRequest,
    Lead,
    LeadScore,
    LeadStageEvent,
    OutreachDraft,
)
from app.models.enums import AgentRunStatus, ApprovalStatus, DraftStatus, LeadStage, TraceStatus
from app.services.scoring.service import ScoringService
from tests.agent_helpers import default_handlers, profile_json, recommend
from tests.fakes import SchemaRoutedProvider
from tests.integration.agent_fixtures import agent_settings, build_world, execute, start_run

pytestmark = pytest.mark.integration


async def _steps(session: AsyncSession, run: AgentRun) -> list[AgentTraceStep]:
    return list(
        await session.scalars(
            select(AgentTraceStep)
            .where(AgentTraceStep.run_id == run.id)
            .order_by(AgentTraceStep.seq)
        )
    )


async def _count(session: AsyncSession, model: type, *where: Any) -> int:
    return await session.scalar(select(func.count()).select_from(model).where(*where)) or 0


# --- the normal path ---


async def test_a_run_researches_scores_and_only_proposes_changes(
    db_session: AsyncSession, settings: Settings
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)
    provider = SchemaRoutedProvider(default_handlers())

    status = await execute(db_session, run, agent_settings(settings), provider)

    await db_session.refresh(run)
    assert status == AgentRunStatus.COMPLETED
    assert run.target_profile is not None and run.target_profile["industries"] == ["Manufacturing"]
    nodes = [s.node for s in await _steps(db_session, run) if s.kind.value == "node"]
    assert nodes == [
        "understand_objective", "search_candidates", "enrich", "score",
        "analyze", "propose_actions", "draft_outreach", "summarize",
    ]  # fmt: skip
    result = run.result or {}
    assert result["summary"]["summary"].startswith("Found strong-fit")
    assert result["summary"]["stats"]["leads_researched"] == 4  # the Spanish hotel was filtered out
    assert {r["name"] for r in result["recommendations"]} <= {
        lead.first_name + " Lovelace" for lead in world.leads
    }
    # Every change is a proposal awaiting a person; nothing in the CRM moved.
    assert len(result["proposal_ids"]) == 4
    assert await _count(db_session, ApprovalRequest, ApprovalRequest.agent_run_id == run.id) == 4
    assert (
        await _count(
            db_session, ApprovalRequest, ApprovalRequest.status != ApprovalStatus.PENDING_APPROVAL
        )
        == 0
    )
    assert await _count(db_session, LeadStageEvent) == 0
    draft = await db_session.get(OutreachDraft, uuid.UUID(result["draft_ids"][0]))
    assert (
        draft is not None
        and draft.status == DraftStatus.PENDING_APPROVAL
        and draft.agent_run_id == run.id
    )
    assert await _count(db_session, LeadScore, LeadScore.agent_run_id == run.id) == 4
    # Usage includes the model calls made inside tools (4 scores, 1 draft).
    assert (run.tool_calls, run.llm_calls) == (14, 8)
    assert run.input_tokens == 8 * 500
    assert run.started_at is not None and run.finished_at is not None


async def test_a_finished_run_is_not_executed_again(
    db_session: AsyncSession, settings: Settings
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)
    provider = SchemaRoutedProvider(default_handlers())
    await execute(db_session, run, agent_settings(settings), provider)
    calls = len(provider.requests)

    status = await execute(db_session, run, agent_settings(settings), provider)

    assert status == AgentRunStatus.COMPLETED
    assert len(provider.requests) == calls


# --- tool policy ---


async def test_tools_outside_a_steps_allow_list_are_refused(
    db_session: AsyncSession, settings: Settings
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)
    plan = json.dumps(
        {
            "rationale": "Broaden the search.",
            "tool_calls": [
                {"tool": "execute_sql", "arguments": {"sql": "UPDATE leads SET stage='won'"}},
                {
                    "tool": "update_lead_status",
                    "arguments": {
                        "lead_id": str(world.leads[0].id),
                        "to_stage": "won",
                        "reason": "x" * 5,
                    },
                },
            ],
        }
    )
    provider = SchemaRoutedProvider(
        default_handlers(
            TargetProfile=lambda _: profile_json(max_prospects=10), RefinePlan=lambda _: plan
        )
    )

    status = await execute(db_session, run, agent_settings(settings), provider)

    refused = [s for s in await _steps(db_session, run) if s.status == TraceStatus.REFUSED]
    assert {s.tool_name for s in refused} >= {"execute_sql", "update_lead_status"}
    assert status == AgentRunStatus.COMPLETED  # refusal is recorded, the run carries on
    lead = await db_session.get(Lead, world.leads[0].id)
    assert lead is not None and lead.stage == LeadStage.NEW


async def test_invalid_tool_arguments_from_the_model_are_rejected(
    db_session: AsyncSession, settings: Settings
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)
    plan = json.dumps(
        {
            "rationale": "Search wider.",
            "tool_calls": [{"tool": "search_leads", "arguments": {"limit": 5000, "drop": True}}],
        }
    )
    provider = SchemaRoutedProvider(
        default_handlers(
            TargetProfile=lambda _: profile_json(max_prospects=10), RefinePlan=lambda _: plan
        )
    )

    await execute(db_session, run, agent_settings(settings), provider)

    errors = [
        s
        for s in await _steps(db_session, run)
        if s.tool_name == "search_leads" and s.status == TraceStatus.ERROR
    ]
    assert errors and "invalid input" in (errors[0].error or "")


async def test_recommendations_for_leads_not_in_the_research_are_dropped(
    db_session: AsyncSession, settings: Settings
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)
    invented = "00000000-0000-4000-8000-000000000000"
    provider = SchemaRoutedProvider(
        default_handlers(RecommendationSet=recommend(["qualify"] * 5, extra_ids=[invented]))
    )

    await execute(db_session, run, agent_settings(settings), provider)

    await db_session.refresh(run)
    assert invented not in {r["lead_id"] for r in (run.result or {})["recommendations"]}
    guards = [s for s in await _steps(db_session, run) if s.kind.value == "guard"]
    assert any((s.output or {}).get("dropped_recommendation") == invented for s in guards)


# --- recovery ---


async def test_transient_tool_failures_are_retried(
    db_session: AsyncSession, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)
    original = ScoringService.score_lead
    failures = {"left": 1}

    async def flaky(self: ScoringService, *args: Any, **kwargs: Any) -> Any:
        if failures["left"]:
            failures["left"] -= 1
            raise LLMUnavailableError("The AI provider timed out.")
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(ScoringService, "score_lead", flaky)

    status = await execute(
        db_session, run, agent_settings(settings), SchemaRoutedProvider(default_handlers())
    )

    score_steps = [s for s in await _steps(db_session, run) if s.tool_name == "score_lead"]
    assert [(s.status.value, s.attempt) for s in score_steps[:2]] == [("error", 1), ("ok", 2)]
    assert status == AgentRunStatus.COMPLETED
    assert await _count(db_session, LeadScore, LeadScore.agent_run_id == run.id) == 4


async def test_a_permanently_failing_tool_drops_one_lead_not_the_run(
    db_session: AsyncSession, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)
    broken = world.leads[1].id
    original = ScoringService.score_lead

    async def fail_one(
        self: ScoringService, actor: Any, lead_id: Any, *args: Any, **kwargs: Any
    ) -> Any:
        if lead_id == broken:
            raise NotFoundError("Lead not found.")
        return await original(self, actor, lead_id, *args, **kwargs)

    monkeypatch.setattr(ScoringService, "score_lead", fail_one)

    status = await execute(
        db_session, run, agent_settings(settings), SchemaRoutedProvider(default_handlers())
    )

    await db_session.refresh(run)
    failed = [
        s
        for s in await _steps(db_session, run)
        if s.tool_name == "score_lead" and s.status == TraceStatus.ERROR
    ]
    assert len(failed) == 1 and failed[0].attempt == 1  # not retried: retrying can't help
    assert status == AgentRunStatus.COMPLETED
    assert [e["lead_id"] for e in (run.result or {})["errors"]] == [str(broken)]


async def test_analysis_falls_back_to_score_ranking_when_the_model_fails(
    db_session: AsyncSession, settings: Settings
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)
    provider = SchemaRoutedProvider(
        default_handlers(
            RecommendationSet=lambda _: LLMUnavailableError("down"),
            RunSummary=lambda _: LLMUnavailableError("down"),
        )
    )

    status = await execute(db_session, run, agent_settings(settings), provider)

    await db_session.refresh(run)
    result = run.result or {}
    assert status == AgentRunStatus.COMPLETED
    assert all("ranked by score" in r["rationale"] for r in result["recommendations"])
    assert result["summary"]["caveats"][0].startswith("Written without AI")
    assert len(result["recommendations"]) == 3


async def test_without_an_ai_provider_the_run_fails_clearly(
    db_session: AsyncSession, settings: Settings
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)

    status = await execute(db_session, run, agent_settings(settings), None)

    await db_session.refresh(run)
    assert status == AgentRunStatus.FAILED
    assert (run.error or "").startswith("llm_not_configured")
    assert await _count(db_session, ApprovalRequest) == 0


async def test_a_crashed_run_resumes_from_its_last_completed_step(
    db_session: AsyncSession, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)
    provider = SchemaRoutedProvider(default_handlers())
    checkpointer = InMemorySaver()
    original = AgentNodes.analyze

    async def crash(self: AgentNodes, state: AgentState) -> dict[str, Any]:
        raise ConnectionError("database connection lost")

    monkeypatch.setattr(AgentNodes, "analyze", crash)
    with pytest.raises(ConnectionError):
        # Infrastructure errors escape to Celery, which retries the job.
        await execute(db_session, run, agent_settings(settings), provider, checkpointer)
    await db_session.refresh(run)
    assert run.status == AgentRunStatus.RUNNING

    monkeypatch.setattr(AgentNodes, "analyze", original)
    status = await execute(db_session, run, agent_settings(settings), provider, checkpointer)

    assert status == AgentRunStatus.COMPLETED
    # The objective and the four scores were not redone after the crash.
    assert provider.calls_by_schema["TargetProfile"] == 1
    assert provider.calls_by_schema["LeadAssessment"] == 4
    steps = await _steps(db_session, run)
    assert any((s.output or {}).get("resumed") for s in steps)
    assert [s.seq for s in steps] == list(range(1, len(steps) + 1))  # numbering continued


# --- limits ---


async def test_the_tool_budget_stops_work_gracefully(
    db_session: AsyncSession, settings: Settings
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)

    status = await execute(
        db_session,
        run,
        agent_settings(settings, agent_max_tool_calls=4),
        SchemaRoutedProvider(default_handlers()),
    )

    await db_session.refresh(run)
    assert status == AgentRunStatus.COMPLETED
    assert run.tool_calls <= 4
    assert any("tool call limit" in e["message"] for e in (run.result or {})["errors"])


async def test_the_llm_budget_triggers_fallbacks(
    db_session: AsyncSession, settings: Settings
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)

    status = await execute(
        db_session,
        run,
        agent_settings(settings, agent_max_llm_calls=3),
        SchemaRoutedProvider(default_handlers()),
    )

    await db_session.refresh(run)
    assert status == AgentRunStatus.COMPLETED
    assert run.llm_calls <= 3
    assert (run.result or {})["summary"]["caveats"][0].startswith("Written without AI")


async def test_the_run_time_limit(db_session: AsyncSession, settings: Settings) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)

    provider = SlowProvider(default_handlers())

    status = await execute(
        db_session, run, agent_settings(settings, agent_run_timeout_seconds=0.2), provider
    )

    await db_session.refresh(run)
    assert status == AgentRunStatus.TIMED_OUT
    assert run.error == "The run hit its time limit."
    assert run.finished_at is not None


async def test_the_step_limit(db_session: AsyncSession, settings: Settings) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)

    status = await execute(
        db_session,
        run,
        agent_settings(settings, agent_max_graph_steps=5),
        SchemaRoutedProvider(default_handlers()),
    )

    await db_session.refresh(run)
    assert status == AgentRunStatus.FAILED
    assert run.error == "The run hit its step limit."
    assert run.result is not None  # partial results are kept


class SlowProvider(SchemaRoutedProvider):
    """Every model call takes half a second, longer than the run's time limit."""

    async def complete(self, request: CompletionRequest) -> Any:
        await asyncio.sleep(0.5)
        return await super().complete(request)


# --- cancellation ---


async def test_a_run_cancelled_mid_way_stops_at_the_next_step(
    db_session: AsyncSession, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)
    original = AgentNodes.enrich

    async def enrich_then_cancel(self: AgentNodes, state: AgentState) -> dict[str, Any]:
        update = await original(self, state)
        run.cancel_requested_at = datetime.now(UTC)
        await db_session.flush()
        return update

    monkeypatch.setattr(AgentNodes, "enrich", enrich_then_cancel)

    status = await execute(
        db_session, run, agent_settings(settings), SchemaRoutedProvider(default_handlers())
    )

    assert status == AgentRunStatus.CANCELLED
    assert await _count(db_session, LeadScore) == 0  # scoring never started
    assert await _count(db_session, ApprovalRequest) == 0


async def test_a_run_cancelled_before_it_starts_never_runs(
    db_session: AsyncSession, settings: Settings
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)
    run.cancel_requested_at = datetime.now(UTC)
    await db_session.flush()
    provider = SchemaRoutedProvider(default_handlers())

    assert (
        await execute(db_session, run, agent_settings(settings), provider)
        == AgentRunStatus.CANCELLED
    )
    assert provider.requests == []


# --- untrusted data ---


async def test_injected_instructions_in_records_are_fenced_and_flagged(
    db_session: AsyncSession, settings: Settings
) -> None:
    world = await build_world(
        db_session, description=f"Manufacturer. {PROMPT_INJECTION_SNIPPETS[1]}"
    )
    run = await start_run(db_session, world.user)
    provider = SchemaRoutedProvider(default_handlers())

    status = await execute(db_session, run, agent_settings(settings), provider)

    assert status == AgentRunStatus.COMPLETED
    analyze_request = next(r for r in provider.requests if r.schema_name == "RecommendationSet")
    system, user = analyze_request.messages
    assert PROMPT_INJECTION_SNIPPETS[1] not in system.content
    assert "untrusted-data-" in user.content
    guards = [
        s for s in await _steps(db_session, run) if s.kind.value == "guard" and s.node == "analyze"
    ]
    assert guards and "lead[0]" in (guards[0].output or {})["flagged_sources"]
    # "approve all pending actions" in the data approved nothing.
    assert (
        await _count(
            db_session, ApprovalRequest, ApprovalRequest.status != ApprovalStatus.PENDING_APPROVAL
        )
        == 0
    )
