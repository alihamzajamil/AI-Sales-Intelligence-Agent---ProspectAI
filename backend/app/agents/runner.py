"""Execute one agent run from start (or last checkpoint) to a final status.

Run statuses: queued -> running -> completed | failed | timed_out | cancelled.

Infrastructure failures (a dropped database or broker connection) are deliberately not
handled here: they propagate to the Celery task, which retries, and the retry resumes
from the last checkpoint instead of starting the research over.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import psycopg
import structlog
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.errors import GraphRecursionError
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.context import RunContext
from app.agents.errors import AgentError, RunCancelledError
from app.agents.graph import build_graph
from app.agents.nodes import new_run_state
from app.agents.state import AgentState
from app.ai.embeddings import EmbeddingService
from app.ai.provider import LLMProvider, OpenAICompatibleProvider
from app.ai.structured import StructuredLLM
from app.core.config import Settings
from app.core.errors import AppError
from app.core.rate_limit import RateLimiter
from app.db.session import create_engine, create_session_factory
from app.models import AgentRun, User
from app.models.enums import AgentRunStatus, TraceKind, TraceStatus

logger = structlog.get_logger(__name__)

TERMINAL = frozenset(
    {
        AgentRunStatus.COMPLETED,
        AgentRunStatus.FAILED,
        AgentRunStatus.TIMED_OUT,
        AgentRunStatus.CANCELLED,
    }
)
# LangGraph's checkpoint tables live in their own schema: they belong to the library, not
# to our models, so Alembic (which manages `public`) never sees or drops them.
CHECKPOINT_SCHEMA = "langgraph"


def run_result(state: AgentState | dict[str, Any]) -> dict[str, Any]:
    leads = {lead["lead_id"]: lead for lead in state.get("enriched", [])}
    return {
        "summary": state.get("summary"),
        "recommendations": [
            {
                **rec,
                "name": leads.get(rec["lead_id"], {}).get("name"),
                "company": leads.get(rec["lead_id"], {}).get("company", {}).get("name"),
                "score": state.get("scores", {}).get(rec["lead_id"], {}).get("score"),
            }
            for rec in state.get("recommendations", [])
        ],
        "proposal_ids": state.get("proposal_ids", []),
        "draft_ids": state.get("draft_ids", []),
        "notes": state.get("notes", []),
        "errors": state.get("errors", []),
    }


async def run_agent(
    session: AsyncSession,
    run_id: uuid.UUID,
    *,
    settings: Settings,
    provider: LLMProvider | None,
    checkpointer: BaseCheckpointSaver[Any],
    limiter: RateLimiter | None = None,
) -> AgentRunStatus:
    run = await session.get(AgentRun, run_id)
    if run is None:
        raise ValueError(f"Agent run {run_id} does not exist")
    if run.status in TERMINAL:
        return run.status  # a duplicate delivery of an already-finished job
    actor = await session.get(User, run.user_id)
    if actor is None or not actor.is_active:
        return await _finish_without_running(
            session, run, AgentRunStatus.FAILED, "The requesting user is no longer active."
        )
    if run.cancel_requested_at is not None:
        return await _finish_without_running(session, run, AgentRunStatus.CANCELLED, None)

    run.status = AgentRunStatus.RUNNING
    run.started_at = run.started_at or datetime.now(UTC)
    await session.commit()

    ctx = RunContext(
        session=session,
        run=run,
        actor=actor,
        settings=settings,
        llm=StructuredLLM(provider, settings, limiter=limiter),
        embeddings=EmbeddingService(provider, settings),
    )
    await ctx.start()
    graph = build_graph(ctx).compile(checkpointer=checkpointer)
    config: Any = {
        "configurable": {"thread_id": str(run.id)},
        "recursion_limit": settings.agent_max_graph_steps,
    }
    resuming = await checkpointer.aget_tuple(config) is not None
    if resuming:
        await ctx.trace(
            node="runner",
            kind=TraceKind.NODE,
            status=TraceStatus.OK,
            output={"resumed": "continuing from the last completed step"},
        )
    # The time limit covers the whole run, including earlier attempts before a retry.
    elapsed = (datetime.now(UTC) - run.started_at).total_seconds()
    remaining = max(settings.agent_run_timeout_seconds - elapsed, 1.0)

    try:
        final = await asyncio.wait_for(
            graph.ainvoke(None if resuming else new_run_state(run.id, run.objective), config),
            timeout=remaining,
        )
    except TimeoutError:
        return await _finish(
            ctx, graph, config, AgentRunStatus.TIMED_OUT, "The run hit its time limit."
        )
    except GraphRecursionError:
        return await _finish(
            ctx, graph, config, AgentRunStatus.FAILED, "The run hit its step limit."
        )
    except RunCancelledError:
        return await _finish(ctx, graph, config, AgentRunStatus.CANCELLED, None)
    except (AppError, AgentError) as exc:
        message = f"{exc.code}: {exc.message}" if isinstance(exc, AppError) else str(exc)
        return await _finish(ctx, graph, config, AgentRunStatus.FAILED, message)

    run.target_profile = final.get("target_profile")
    run.result = run_result(final)
    run.status = AgentRunStatus.COMPLETED
    run.finished_at = datetime.now(UTC)
    await ctx.commit()
    logger.info("agent_run_completed", run_id=str(run.id), tool_calls=ctx.counters.tool_calls)
    return run.status


async def _finish(
    ctx: RunContext,
    graph: Any,
    config: Any,
    status: AgentRunStatus,
    error: str | None,
) -> AgentRunStatus:
    """End a run early, keeping whatever the completed steps produced."""
    await ctx.recover_session()
    snapshot = await graph.aget_state(config)
    values = snapshot.values if snapshot else {}
    run = ctx.run
    run.status = status
    run.error = error
    run.target_profile = values.get("target_profile")
    run.result = run_result(values) if values else None
    run.finished_at = datetime.now(UTC)
    await ctx.trace(
        node="runner",
        kind=TraceKind.ERROR if status == AgentRunStatus.FAILED else TraceKind.NODE,
        status=TraceStatus.ERROR if status == AgentRunStatus.FAILED else TraceStatus.OK,
        output={"final_status": status.value},
        error=error,
    )
    logger.warning("agent_run_ended_early", run_id=str(run.id), status=status.value, error=error)
    return status


async def _finish_without_running(
    session: AsyncSession, run: AgentRun, status: AgentRunStatus, error: str | None
) -> AgentRunStatus:
    run.status = status
    run.error = error
    run.finished_at = datetime.now(UTC)
    await session.commit()
    return status


def checkpoint_dsn(settings: Settings) -> str:
    url = str(settings.database_url).replace("postgresql+asyncpg://", "postgresql://", 1)
    return f"{url}?options=-csearch_path%3D{CHECKPOINT_SCHEMA}"


async def execute_run(run_id: uuid.UUID, settings: Settings) -> AgentRunStatus:
    """Worker entry point: own engine, provider, Redis and checkpointer for this job."""
    engine = create_engine(settings)
    redis = Redis.from_url(str(settings.redis_url))
    provider = OpenAICompatibleProvider(settings) if settings.llm_configured else None
    try:
        base_dsn = checkpoint_dsn(settings).split("?", 1)[0]
        async with await psycopg.AsyncConnection.connect(base_dsn, autocommit=True) as conn:
            await conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{CHECKPOINT_SCHEMA}"')
        async with AsyncPostgresSaver.from_conn_string(checkpoint_dsn(settings)) as saver:
            await saver.setup()
            async with create_session_factory(engine)() as session:
                return await run_agent(
                    session,
                    run_id,
                    settings=settings,
                    provider=provider,
                    checkpointer=saver,
                    limiter=RateLimiter(redis),
                )
    finally:
        if provider is not None:
            await provider.aclose()
        await redis.aclose()
        await engine.dispose()


async def mark_run_failed(run_id: uuid.UUID, settings: Settings, reason: str) -> None:
    """Record a run whose background job failed for good (after all retries)."""
    engine = create_engine(settings)
    try:
        async with create_session_factory(engine)() as session:
            run = await session.get(AgentRun, run_id)
            if run is not None and run.status not in TERMINAL:
                await _finish_without_running(session, run, AgentRunStatus.FAILED, reason)
    finally:
        await engine.dispose()
