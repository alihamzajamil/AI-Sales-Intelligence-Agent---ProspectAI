"""The background job: Celery retries and the Postgres checkpointer used in production."""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import psycopg
import pytest
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

import app.tasks.agent as agent_tasks
from app.agents.nodes import AgentNodes
from app.agents.runner import CHECKPOINT_SCHEMA, checkpoint_dsn, run_agent
from app.agents.state import AgentState
from app.core.config import Settings
from app.models.enums import AgentRunStatus
from app.tasks.agent import run_agent_task
from app.tasks.celery_app import celery_app
from tests.agent_helpers import default_handlers
from tests.fakes import SchemaRoutedProvider
from tests.integration.agent_fixtures import agent_settings, build_world, start_run

pytestmark = pytest.mark.integration


# --- Celery ---


def test_the_job_is_configured_to_survive_worker_crashes() -> None:
    assert celery_app.conf.task_acks_late is True
    assert celery_app.conf.task_reject_on_worker_lost is True
    assert run_agent_task.max_retries == 2
    assert OperationalError in run_agent_task.autoretry_for


def test_infrastructure_errors_are_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts: list[uuid.UUID] = []

    async def flaky(run_id: uuid.UUID, settings: Settings) -> AgentRunStatus:
        attempts.append(run_id)
        if len(attempts) == 1:
            raise OperationalError("SELECT 1", {}, Exception("connection reset"))
        return AgentRunStatus.COMPLETED

    monkeypatch.setattr(agent_tasks, "execute_run", flaky)
    run_id = uuid.uuid4()

    result = run_agent_task.apply(args=[str(run_id)])

    assert result.get() == "completed"
    assert attempts == [run_id, run_id]


def test_a_job_that_keeps_failing_marks_its_run_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[tuple[uuid.UUID, str]] = []

    async def always_down(run_id: uuid.UUID, settings: Settings) -> AgentRunStatus:
        raise ConnectionError("broker unreachable")

    async def record(run_id: uuid.UUID, settings: Settings, reason: str) -> None:
        recorded.append((run_id, reason))

    monkeypatch.setattr(agent_tasks, "execute_run", always_down)
    monkeypatch.setattr(agent_tasks, "mark_run_failed", record)
    run_id = uuid.uuid4()

    result = run_agent_task.apply(args=[str(run_id)])

    assert result.failed()
    assert recorded == [
        (run_id, "The background job failed (ConnectionError). Start a new run to retry.")
    ]


# --- Postgres checkpointer ---


@pytest.fixture
async def postgres_saver(settings: Settings) -> AsyncIterator[AsyncPostgresSaver]:
    base = checkpoint_dsn(settings).split("?", 1)[0]
    async with await psycopg.AsyncConnection.connect(base, autocommit=True) as conn:
        await conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{CHECKPOINT_SCHEMA}"')
    async with AsyncPostgresSaver.from_conn_string(checkpoint_dsn(settings)) as saver:
        await saver.setup()
        yield saver


async def test_a_run_resumes_from_a_postgres_checkpoint(
    db_session: AsyncSession,
    settings: Settings,
    postgres_saver: AsyncPostgresSaver,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = await build_world(db_session)
    run = await start_run(db_session, world.user)
    provider = SchemaRoutedProvider(default_handlers())
    original = AgentNodes.propose_actions

    async def crash(self: AgentNodes, state: AgentState) -> dict[str, Any]:
        raise ConnectionError("worker lost its database connection")

    kwargs: dict[str, Any] = {
        "settings": agent_settings(settings),
        "provider": provider,
        "checkpointer": postgres_saver,
    }
    try:
        monkeypatch.setattr(AgentNodes, "propose_actions", crash)
        with pytest.raises(ConnectionError):
            await run_agent(db_session, run.id, **kwargs)
        monkeypatch.setattr(AgentNodes, "propose_actions", original)

        status = await run_agent(db_session, run.id, **kwargs)

        assert status == AgentRunStatus.COMPLETED
        assert provider.calls_by_schema["RecommendationSet"] == 1  # analysis wasn't redone
        # Checkpoints live in their own schema, out of Alembic's way.
        cursor = await postgres_saver.conn.execute(  # type: ignore[union-attr]
            "SELECT count(*) AS n FROM information_schema.tables WHERE table_schema = %s",
            (CHECKPOINT_SCHEMA,),
        )
        row = await cursor.fetchone()
        assert row is not None and row["n"] >= 3
    finally:
        await postgres_saver.adelete_thread(str(run.id))
