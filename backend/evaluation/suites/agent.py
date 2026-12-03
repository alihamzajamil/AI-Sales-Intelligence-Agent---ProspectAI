"""Agent suite: research objectives with checkable answers, run against a fresh database.

A task counts as completed only if the run finished, recommended at least one lead, and
every recommended lead actually matches the objective's constraints. "The run returned
something" isn't enough.
"""

import asyncio
import time
from argparse import Namespace
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import asyncpg
from alembic import command
from alembic.config import Config
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.runner import run_agent
from app.ai.provider import LLMProvider
from app.ai.structured import StructuredLLM
from app.core.config import Settings
from app.core.passwords import hash_password
from app.db.seed.generator import generate_seed_data
from app.db.seed.loader import load_seed_data
from app.models import AgentRun, AgentTraceStep, Company, Lead, User
from app.models.enums import AgentRunStatus, TraceKind, TraceStatus, UserRole
from app.schemas.scoring import BulkScoreRequest
from app.services.scoring.service import ScoringService
from evaluation.metrics import mean

BACKEND_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class AgentTask:
    id: str
    objective: str
    industries: frozenset[str] = frozenset()
    countries: frozenset[str] = frozenset()


TASKS: tuple[AgentTask, ...] = (
    AgentTask(
        "logistics-uk",
        "Find finance leaders at logistics and supply-chain companies in the United "
        "Kingdom who might need AP automation.",
        frozenset({"Logistics & Supply Chain"}),
        frozenset({"United Kingdom"}),
    ),
    AgentTask(
        "manufacturing-de",
        "Research German manufacturers and recommend the best finance contacts for "
        "an accounts-payable automation pitch.",
        frozenset({"Manufacturing"}),
        frozenset({"Germany"}),
    ),
    AgentTask(
        "distribution-us",
        "Which wholesale distributors in the United States have controllers or CFOs "
        "we should contact about invoice processing?",
        frozenset({"Wholesale Distribution"}),
        frozenset({"United States"}),
    ),
    AgentTask(
        "retail-any",
        "Find retail and e-commerce companies with signs of invoice volume problems "
        "and suggest next steps.",
        frozenset({"Retail & E-commerce"}),
    ),
    AgentTask(
        "ireland-any",
        "Identify our strongest prospects in Ireland for AP automation.",
        countries=frozenset({"Ireland"}),
    ),
    AgentTask(
        "healthcare",
        "Look at healthcare services groups and tell me which finance leaders are worth a meeting.",
        frozenset({"Healthcare Services"}),
    ),
    AgentTask(
        "canada-ops",
        "Find operations or procurement leaders in Canada at companies that match "
        "our ideal customer profile.",
        countries=frozenset({"Canada"}),
    ),
    AgentTask(
        "audit-pain",
        "Find companies whose descriptions mention audit findings or duplicate "
        "payments, in any target industry, and draft outreach for the best ones.",
    ),
)


@dataclass
class TaskOutcome:
    task_id: str
    status: str
    completed: bool
    reason: str | None
    recommendations: int = 0
    constraint_violations: int = 0
    tool_calls_ok: int = 0
    tool_calls_failed: int = 0
    tool_calls_refused: int = 0
    llm_calls: int = 0
    duration_seconds: float = 0.0
    cost_usd: Decimal = Decimal(0)


@dataclass
class AgentResult:
    status: Literal["completed", "not_run"]
    reason: str | None = None
    tasks: list[TaskOutcome] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)


def eval_database_url(settings: Settings) -> str:
    base, _, name = str(settings.database_url).rpartition("/")
    return f"{base}/{name}_eval"


async def prepare_eval_database(settings: Settings) -> str:
    """Recreate `<db>_eval`, migrate it and load the demo dataset with rules scores."""
    url = eval_database_url(settings)
    server, _, name = url.replace("postgresql+asyncpg://", "postgresql://", 1).rpartition("/")
    conn = await asyncpg.connect(f"{server}/postgres")
    try:
        # A fresh database each time, so results don't depend on earlier runs.
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await conn.execute(f'CREATE DATABASE "{name}"')
    finally:
        await conn.close()
    config = Config(
        str(BACKEND_ROOT / "alembic.ini"), cmd_opts=Namespace(x=[f"database_url={url}"])
    )
    # Alembic's env.py starts its own event loop, so it runs in a worker thread.
    await asyncio.to_thread(command.upgrade, config, "head")
    return url


async def _seed(session: AsyncSession, settings: Settings) -> User:
    data = generate_seed_data(seed=42, reference_time=datetime.now(UTC))
    await load_seed_data(session, data, password_hash=hash_password("evaluation-only-user"))
    admin = await session.scalar(select(User).where(User.role == UserRole.ADMIN))
    assert admin is not None
    await ScoringService(session, StructuredLLM(None, settings)).bulk_score(
        admin, BulkScoreRequest()
    )
    manager = await session.scalar(select(User).where(User.role == UserRole.MANAGER))
    assert manager is not None
    return manager


async def _check(session: AsyncSession, task: AgentTask, run: AgentRun) -> TaskOutcome:
    steps = list(
        await session.scalars(select(AgentTraceStep).where(AgentTraceStep.run_id == run.id))
    )
    tools = [s for s in steps if s.kind == TraceKind.TOOL]
    recommendations = (run.result or {}).get("recommendations", [])
    violations = 0
    for rec in recommendations:
        row = (
            await session.execute(
                select(Company.industry, Company.country)
                .join(Lead)
                .where(Lead.id == rec["lead_id"])
            )
        ).one_or_none()
        if (
            row is None
            or (task.industries and row[0] not in task.industries)
            or (task.countries and row[1] not in task.countries)
        ):
            violations += 1
    completed = run.status == AgentRunStatus.COMPLETED and bool(recommendations) and violations == 0
    reason = None
    if run.status != AgentRunStatus.COMPLETED:
        reason = f"run {run.status.value}: {run.error}"
    elif not recommendations:
        reason = "no recommendations"
    elif violations:
        reason = f"{violations} recommendation(s) outside the objective"
    duration = (
        (run.finished_at - run.started_at).total_seconds()
        if run.finished_at and run.started_at
        else 0.0
    )
    return TaskOutcome(
        task_id=task.id,
        status=run.status.value,
        completed=completed,
        reason=reason,
        recommendations=len(recommendations),
        constraint_violations=violations,
        tool_calls_ok=sum(1 for s in tools if s.status == TraceStatus.OK),
        tool_calls_failed=sum(1 for s in tools if s.status == TraceStatus.ERROR),
        tool_calls_refused=sum(1 for s in tools if s.status == TraceStatus.REFUSED),
        llm_calls=run.llm_calls,
        duration_seconds=duration,
        cost_usd=run.cost_usd,
    )


async def run_agent_suite(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    provider: LLMProvider | None,
    tasks: tuple[AgentTask, ...] = TASKS,
) -> AgentResult:
    if provider is None:
        return AgentResult("not_run", reason="No AI provider configured (LLM_API_KEY).")
    async with session_factory() as session:
        user = await _seed(session, settings)
    outcomes = []
    for task in tasks:
        async with session_factory() as session:
            run = AgentRun(user_id=user.id, objective=task.objective, status=AgentRunStatus.QUEUED)
            session.add(run)
            await session.commit()
            started = time.perf_counter()
            await run_agent(
                session, run.id, settings=settings, provider=provider, checkpointer=InMemorySaver()
            )
            await session.refresh(run)
            outcome = await _check(session, task, run)
            if not outcome.duration_seconds:
                outcome.duration_seconds = time.perf_counter() - started
            outcomes.append(outcome)

    completed = [o for o in outcomes if o.completed]
    tool_ok = sum(o.tool_calls_ok for o in outcomes)
    tool_attempted = tool_ok + sum(o.tool_calls_failed for o in outcomes)
    return AgentResult(
        "completed",
        tasks=outcomes,
        metrics={
            "tasks": len(outcomes),
            "task_completion_rate": len(completed) / len(outcomes),
            "tool_call_success_rate": tool_ok / tool_attempted if tool_attempted else None,
            "tool_calls_refused": sum(o.tool_calls_refused for o in outcomes),
            "mean_tool_calls": mean(
                [o.tool_calls_ok + o.tool_calls_failed + o.tool_calls_refused for o in outcomes]
            ),
            "mean_llm_calls": mean([o.llm_calls for o in outcomes]),
            "mean_duration_seconds": mean([o.duration_seconds for o in outcomes]),
            "mean_cost_per_completed_task_usd": (
                str(sum((o.cost_usd for o in completed), Decimal(0)) / len(completed))
                if completed
                else None
            ),
        },
    )
