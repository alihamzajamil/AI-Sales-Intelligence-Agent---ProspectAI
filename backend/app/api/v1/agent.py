import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession, RateLimiterDep, SettingsDep
from app.models.enums import AgentRunStatus
from app.schemas.agent import AgentRunCreate, AgentRunRead, TraceStepRead
from app.schemas.common import Page, PageParams
from app.services.agent_runs import AgentRunService, Dispatch

router = APIRouter(prefix="/agent/runs", tags=["agent"])


def celery_dispatch(run_id: uuid.UUID) -> None:
    # Imported lazily so the API process doesn't load Celery until it actually enqueues.
    from app.tasks.agent import run_agent_task

    run_agent_task.delay(str(run_id))


def get_dispatch() -> Dispatch:
    return celery_dispatch


def get_run_service(session: DbSession, settings: SettingsDep) -> AgentRunService:
    return AgentRunService(session, settings)


RunServiceDep = Annotated[AgentRunService, Depends(get_run_service)]


@router.post("", response_model=AgentRunRead, status_code=status.HTTP_202_ACCEPTED)
async def start_run(
    payload: AgentRunCreate,
    user: CurrentUser,
    runs: RunServiceDep,
    limiter: RateLimiterDep,
    dispatch: Annotated[Dispatch, Depends(get_dispatch)],
) -> AgentRunRead:
    """Queue a research run. Poll the run and its trace to follow progress."""
    return await runs.start(user, payload, dispatch=dispatch, limiter=limiter)


@router.get("", response_model=Page[AgentRunRead])
async def list_runs(
    user: CurrentUser,
    runs: RunServiceDep,
    page: Annotated[PageParams, Depends()],
    status_: Annotated[AgentRunStatus | None, Query(alias="status")] = None,
    mine: bool = False,
) -> Page[AgentRunRead]:
    return await runs.list_runs(user, page, status=status_, mine=mine)


@router.get("/{run_id}", response_model=AgentRunRead)
async def get_run(run_id: uuid.UUID, user: CurrentUser, runs: RunServiceDep) -> AgentRunRead:
    return await runs.get(user, run_id)


@router.get("/{run_id}/trace", response_model=list[TraceStepRead])
async def get_trace(
    run_id: uuid.UUID,
    user: CurrentUser,
    runs: RunServiceDep,
    after_seq: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[TraceStepRead]:
    return await runs.trace(user, run_id, after_seq=after_seq, limit=limit)


@router.post("/{run_id}/cancel", response_model=AgentRunRead)
async def cancel_run(run_id: uuid.UUID, user: CurrentUser, runs: RunServiceDep) -> AgentRunRead:
    return await runs.cancel(user, run_id)
