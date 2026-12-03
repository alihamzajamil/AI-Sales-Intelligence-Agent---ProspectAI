"""Store evaluation runs in the evaluation_* tables, for the dashboard and for history."""

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EvaluationDataset, EvaluationResult, EvaluationRun
from app.models.enums import EvaluationRunStatus, EvaluationSuite
from evaluation.suites.agent import AgentResult
from evaluation.suites.outreach import OutreachResult
from evaluation.suites.scoring import StrategyResult


async def _dataset_row(session: AsyncSession, meta: dict[str, Any]) -> EvaluationDataset:
    row = await session.scalar(
        select(EvaluationDataset).where(
            EvaluationDataset.name == meta["name"], EvaluationDataset.version == meta["version"]
        )
    )
    if row is not None:
        if row.checksum_sha256 != meta["sha256"]:
            # Same name and version but different content would make history misleading.
            raise ValueError(
                f"Dataset {meta['name']} v{meta['version']} is already recorded with different "
                "content. Bump the dataset version when its contents change."
            )
        return row
    row = EvaluationDataset(
        name=meta["name"],
        version=meta["version"],
        description="Synthetic labelled leads (see evaluation/dataset.py for the labelling rule).",
        path=meta["path"],
        item_count=meta["items"],
        checksum_sha256=meta["sha256"],
    )
    session.add(row)
    await session.flush()
    return row


async def persist(
    session: AsyncSession,
    *,
    dataset_meta: dict[str, Any],
    config: dict[str, Any],
    started_at: datetime,
    finished_at: datetime,
    scoring: list[StrategyResult],
    outreach: OutreachResult | None,
    agent: AgentResult | None,
) -> list[str]:
    """Save every suite that actually ran; suites that didn't run aren't recorded as
    failures, because nothing failed."""
    dataset = await _dataset_row(session, dataset_meta)
    run_ids: list[str] = []

    def new_run(
        suite: EvaluationSuite, run_config: dict[str, Any], metrics: dict[str, Any]
    ) -> EvaluationRun:
        run = EvaluationRun(
            dataset_id=dataset.id,
            suite=suite,
            status=EvaluationRunStatus.COMPLETED,
            config={**config, **run_config},
            metrics=metrics,
            started_at=started_at,
            finished_at=finished_at,
        )
        session.add(run)
        return run

    for strategy in scoring:
        if strategy.status != "completed":
            continue
        run = new_run(EvaluationSuite.SCORING, {"strategy": strategy.strategy}, strategy.metrics)
        await session.flush()
        session.add_all(
            EvaluationResult(
                run_id=run.id,
                item_key=item.item_id,
                strategy=strategy.strategy,
                expected={"qualified": item.expected},
                predicted={"qualified": item.predicted, "qualification": item.qualification},
                score=item.score,
                passed=None if item.predicted is None else item.predicted == item.expected,
                details={
                    "ai_status": item.ai_status,
                    "excluded_reason": item.excluded_reason,
                    "tags": item.tags,
                },
            )
            for item in strategy.items
        )
        run_ids.append(str(run.id))

    if outreach is not None and outreach.status == "completed":
        run = new_run(EvaluationSuite.OUTREACH, {}, outreach.metrics)
        await session.flush()
        session.add_all(
            EvaluationResult(
                run_id=run.id,
                item_key=d.item_id,
                strategy=d.tone,
                expected=None,
                predicted={"grounded": d.grounded, "personalized": d.personalized},
                score=None,
                passed=None if d.error else bool(d.grounded and d.personalized),
                details={"judge": d.judge, "error": d.error, "word_count": d.word_count},
            )
            for d in outreach.drafts
        )
        run_ids.append(str(run.id))

    if agent is not None and agent.status == "completed":
        run = new_run(EvaluationSuite.AGENT, {}, agent.metrics)
        await session.flush()
        session.add_all(
            EvaluationResult(
                run_id=run.id,
                item_key=t.task_id,
                strategy="agent",
                expected=None,
                predicted={"status": t.status, "recommendations": t.recommendations},
                score=None,
                passed=t.completed,
                details={"reason": t.reason, "llm_calls": t.llm_calls, "cost_usd": str(t.cost_usd)},
            )
            for t in agent.tasks
        )
        run_ids.append(str(run.id))

    await session.commit()
    return run_ids
