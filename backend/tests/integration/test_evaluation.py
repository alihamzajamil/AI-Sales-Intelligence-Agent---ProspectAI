import uuid
from datetime import UTC, datetime
from pathlib import Path

import asyncpg
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.structured import StructuredLLM
from app.core.config import Settings
from app.db.seed.catalog import DEFAULT_SCORING_CONFIG, PRODUCT_DESCRIPTION
from app.db.session import create_engine, create_session_factory
from app.models import EvaluationResult, EvaluationRun
from app.schemas.scoring import ScoringConfig
from evaluation.dataset import load_dataset
from evaluation.persistence import persist
from evaluation.suites.agent import (
    AgentTask,
    eval_database_url,
    prepare_eval_database,
    run_agent_suite,
)
from evaluation.suites.scoring import run_scoring_suite
from tests.agent_helpers import default_handlers, profile_json
from tests.fakes import SchemaRoutedProvider
from tests.integration.agent_fixtures import agent_settings
from tests.integration.factories import login_headers, make_login_user

pytestmark = pytest.mark.integration

DATASET = Path(__file__).resolve().parents[2] / "datasets" / "leads.json"


async def _rules_run(
    session: AsyncSession, settings: Settings, version: str = "1.0", sha: str | None = None
) -> list[str]:
    dataset, real_sha = load_dataset(DATASET)
    scoring = await run_scoring_suite(
        dataset,
        strategies=["rules", "hybrid"],
        llm=StructuredLLM(None, settings),
        product_description=PRODUCT_DESCRIPTION,
        config=ScoringConfig.model_validate(DEFAULT_SCORING_CONFIG),
    )
    now = datetime.now(UTC)
    return await persist(
        session,
        dataset_meta={
            "name": dataset.name,
            "version": version,
            "path": str(DATASET),
            "sha256": sha or real_sha,
            "items": len(dataset.items),
        },
        config={"model": None},
        started_at=now,
        finished_at=now,
        scoring=scoring,
        outreach=None,
        agent=None,
    )


async def test_only_suites_that_ran_are_stored(
    db_session: AsyncSession, settings: Settings
) -> None:
    run_ids = await _rules_run(db_session, settings)

    assert len(run_ids) == 1  # hybrid didn't run (no provider), so it isn't stored at all
    run = await db_session.get(EvaluationRun, uuid.UUID(run_ids[0]))
    assert run is not None and run.config["strategy"] == "rules"
    results = await db_session.scalar(
        select(func.count()).select_from(EvaluationResult).where(EvaluationResult.run_id == run.id)
    )
    assert results == 120


async def test_changed_content_needs_a_new_dataset_version(
    db_session: AsyncSession, settings: Settings
) -> None:
    await _rules_run(db_session, settings)

    with pytest.raises(ValueError, match="Bump the dataset version"):
        await _rules_run(db_session, settings, sha="0" * 64)


async def test_evaluation_api_lists_runs_and_misclassified_items(
    api_client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    run_id = (await _rules_run(db_session, settings))[0]
    rep = await make_login_user(db_session)
    headers = await login_headers(api_client, rep)

    runs = (
        await api_client.get(
            "/api/v1/evaluations/runs", params={"suite": "scoring"}, headers=headers
        )
    ).json()
    detail = (await api_client.get(f"/api/v1/evaluations/runs/{run_id}", headers=headers)).json()
    wrong = (
        await api_client.get(
            f"/api/v1/evaluations/runs/{run_id}/results",
            params={"failed_only": True, "page_size": 100},
            headers=headers,
        )
    ).json()

    assert runs["total"] == 1
    assert detail["dataset"]["item_count"] == 120
    confusion = detail["metrics"]["classification"]["confusion"]
    assert wrong["total"] == confusion["fp"] + confusion["fn"]
    assert all(item["passed"] is False for item in wrong["items"])
    assert (
        await api_client.get(f"/api/v1/evaluations/runs/{uuid.uuid4()}", headers=headers)
    ).status_code == 404


async def test_agent_suite_harness_on_a_fresh_database(settings: Settings) -> None:
    """Exercises the harness (fresh DB, migrations, seed, runs, checks) with scripted
    answers. The numbers mean nothing about agent quality; the mechanics are what's tested."""
    url = await prepare_eval_database(settings)
    eval_settings = agent_settings(settings, database_url=url)
    engine = create_engine(eval_settings)
    provider = SchemaRoutedProvider(
        default_handlers(
            TargetProfile=lambda _: profile_json(industries=["Manufacturing"], countries=[])
        )
    )
    tasks = (
        AgentTask(
            "matching", "Find finance leaders at manufacturers.", frozenset({"Manufacturing"})
        ),
        AgentTask("mismatched", "Find finance leaders at hotels.", frozenset({"Hospitality"})),
    )
    try:
        result = await run_agent_suite(
            create_session_factory(engine), eval_settings, provider, tasks
        )
    finally:
        await engine.dispose()
        server, _, name = eval_database_url(settings).replace("+asyncpg", "").rpartition("/")
        conn = await asyncpg.connect(f"{server}/postgres")
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await conn.close()

    outcomes = {t.task_id: t for t in result.tasks}
    assert outcomes["matching"].completed
    # The scripted model recommends manufacturers for the hotel objective: the check catches it.
    assert not outcomes["mismatched"].completed
    assert "outside the objective" in (outcomes["mismatched"].reason or "")
    assert result.metrics["task_completion_rate"] == 0.5
    assert result.metrics["tool_call_success_rate"] == 1.0
