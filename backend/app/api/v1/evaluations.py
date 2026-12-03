import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.api.deps import CurrentUser, DbSession
from app.core.errors import NotFoundError
from app.models import EvaluationResult, EvaluationRun
from app.models.enums import EvaluationSuite
from app.schemas.common import Page, PageParams
from app.schemas.evaluation import EvaluationResultRead, EvaluationRunRead

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


@router.get("/runs", response_model=Page[EvaluationRunRead])
async def list_runs(
    _: CurrentUser,
    session: DbSession,
    page: Annotated[PageParams, Depends()],
    suite: EvaluationSuite | None = None,
) -> Page[EvaluationRunRead]:
    """Stored evaluation runs, newest first. Produced by `python -m evaluation.run`."""
    query = select(EvaluationRun)
    if suite is not None:
        query = query.where(EvaluationRun.suite == suite)
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    runs = await session.scalars(
        query.options(joinedload(EvaluationRun.dataset))
        .order_by(EvaluationRun.started_at.desc(), EvaluationRun.id)
        .offset(page.offset)
        .limit(page.page_size)
    )
    return Page(
        items=[EvaluationRunRead.model_validate(r) for r in runs],
        total=total or 0,
        page=page.page,
        page_size=page.page_size,
    )


@router.get("/runs/{run_id}", response_model=EvaluationRunRead)
async def get_run(run_id: uuid.UUID, _: CurrentUser, session: DbSession) -> EvaluationRunRead:
    run = await session.scalar(
        select(EvaluationRun)
        .where(EvaluationRun.id == run_id)
        .options(joinedload(EvaluationRun.dataset))
    )
    if run is None:
        raise NotFoundError("Evaluation run not found.")
    return EvaluationRunRead.model_validate(run)


@router.get("/runs/{run_id}/results", response_model=Page[EvaluationResultRead])
async def list_results(
    run_id: uuid.UUID,
    _: CurrentUser,
    session: DbSession,
    page: Annotated[PageParams, Depends()],
    failed_only: Annotated[bool, Query(description="Only items the strategy got wrong")] = False,
) -> Page[EvaluationResultRead]:
    if await session.get(EvaluationRun, run_id) is None:
        raise NotFoundError("Evaluation run not found.")
    query = select(EvaluationResult).where(EvaluationResult.run_id == run_id)
    if failed_only:
        query = query.where(EvaluationResult.passed.is_(False))
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    results = await session.scalars(
        query.order_by(EvaluationResult.item_key).offset(page.offset).limit(page.page_size)
    )
    return Page(
        items=[EvaluationResultRead.model_validate(r) for r in results],
        total=total or 0,
        page=page.page,
        page_size=page.page_size,
    )
