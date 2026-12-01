import uuid
from collections.abc import Callable
from datetime import UTC, datetime

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    NotFoundError,
    RateLimitedError,
    ServiceUnavailableError,
)
from app.core.rate_limit import RateLimiter
from app.models import AgentRun, AgentTraceStep, User
from app.models.enums import AgentRunStatus
from app.schemas.agent import AgentRunCreate, AgentRunRead, TraceStepRead
from app.schemas.common import Page, PageParams
from app.services.access import is_manager

logger = structlog.get_logger(__name__)

# Hands a committed run to the background queue. Swapped out in tests.
Dispatch = Callable[[uuid.UUID], None]

_ACTIVE = (AgentRunStatus.QUEUED, AgentRunStatus.RUNNING)


class AgentRunService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings

    async def start(
        self, actor: User, data: AgentRunCreate, *, dispatch: Dispatch, limiter: RateLimiter
    ) -> AgentRunRead:
        active = await self._session.scalar(
            select(func.count())
            .select_from(AgentRun)
            .where(AgentRun.user_id == actor.id, AgentRun.status.in_(_ACTIVE))
        )
        if (active or 0) >= self._settings.agent_max_active_runs_per_user:
            raise RateLimitedError(retry_after_seconds=30)
        # Fail closed: each run can spend real money on model calls.
        await limiter.hit(
            f"agent_runs:user:{actor.id}",
            limit=self._settings.agent_runs_per_user_per_hour,
            window_seconds=3600,
            fail_open=False,
        )
        run = AgentRun(user_id=actor.id, objective=data.objective, status=AgentRunStatus.QUEUED)
        self._session.add(run)
        await self._session.commit()

        try:
            dispatch(run.id)
        except Exception as exc:
            # The broker is unreachable: say so, and don't leave a run that will never start.
            logger.error("agent_dispatch_failed", run_id=str(run.id), error=repr(exc))
            run.status = AgentRunStatus.FAILED
            run.error = "The background queue is unavailable; the run was not started."
            run.finished_at = datetime.now(UTC)
            await self._session.commit()
            raise ServiceUnavailableError("The background queue is unavailable.") from exc
        await self._session.refresh(run)
        return AgentRunRead.model_validate(run)

    async def list_runs(
        self, actor: User, page: PageParams, *, status: AgentRunStatus | None, mine: bool
    ) -> Page[AgentRunRead]:
        query = select(AgentRun)
        # Reps see their own runs; managers can review everyone's.
        if mine or not is_manager(actor):
            query = query.where(AgentRun.user_id == actor.id)
        if status is not None:
            query = query.where(AgentRun.status == status)
        total = await self._session.scalar(select(func.count()).select_from(query.subquery()))
        runs = await self._session.scalars(
            query.order_by(AgentRun.created_at.desc(), AgentRun.id)
            .offset(page.offset)
            .limit(page.page_size)
        )
        return Page(
            items=[AgentRunRead.model_validate(r) for r in runs],
            total=total or 0,
            page=page.page,
            page_size=page.page_size,
        )

    async def get(self, actor: User, run_id: uuid.UUID) -> AgentRunRead:
        return AgentRunRead.model_validate(await self._visible_run(actor, run_id))

    async def trace(
        self, actor: User, run_id: uuid.UUID, *, after_seq: int, limit: int
    ) -> list[TraceStepRead]:
        """Steps after `after_seq`, so a client can poll for just what's new."""
        await self._visible_run(actor, run_id)
        steps = await self._session.scalars(
            select(AgentTraceStep)
            .where(AgentTraceStep.run_id == run_id, AgentTraceStep.seq > after_seq)
            .order_by(AgentTraceStep.seq)
            .limit(limit)
        )
        return [TraceStepRead.model_validate(s) for s in steps]

    async def cancel(self, actor: User, run_id: uuid.UUID) -> AgentRunRead:
        run = await self._session.scalar(
            select(AgentRun)
            .where(AgentRun.id == run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if run is None or (run.user_id != actor.id and not is_manager(actor)):
            raise NotFoundError("Agent run not found.")
        if run.status not in _ACTIVE:
            raise ConflictError(f"The run is already {run.status.value}.")
        now = datetime.now(UTC)
        run.cancel_requested_at = now
        if run.status == AgentRunStatus.QUEUED:
            # Not started yet: cancel outright (the worker also checks before starting).
            run.status = AgentRunStatus.CANCELLED
            run.finished_at = now
        await self._session.commit()
        return AgentRunRead.model_validate(run)

    async def _visible_run(self, actor: User, run_id: uuid.UUID) -> AgentRun:
        run = await self._session.get(AgentRun, run_id)
        if run is None or (run.user_id != actor.id and not is_manager(actor)):
            # Someone else's run is reported as missing rather than forbidden, so run IDs
            # can't be probed.
            raise NotFoundError("Agent run not found.")
        return run
