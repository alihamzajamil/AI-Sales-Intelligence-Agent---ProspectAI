import uuid
from itertools import pairwise

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Lead, LeadStageEvent
from app.models.enums import FUNNEL_STAGES, LeadStage
from app.schemas.pipeline import PipelineSummary, StageConversion, StageCount

_FUNNEL_INDEX = {stage: index for index, stage in enumerate(FUNNEL_STAGES)}


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


class PipelineService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def summary(self, *, owner_id: uuid.UUID | None = None) -> PipelineSummary:
        current = await self._current_stage_counts(owner_id)
        furthest = await self._furthest_funnel_index_per_lead(owner_id)

        # A lead "reached" a stage if it ever got that far, even when users skipped the
        # stages in between (e.g. dragged straight from new to proposal).
        reached = {
            stage: sum(1 for index in furthest if index >= _FUNNEL_INDEX[stage])
            for stage in FUNNEL_STAGES
        }
        won, lost = current.get(LeadStage.WON, 0), current.get(LeadStage.LOST, 0)
        total = sum(current.values())
        return PipelineSummary(
            total_leads=total,
            open_leads=total - won - lost,
            stages=[StageCount(stage=stage, count=current.get(stage, 0)) for stage in LeadStage],
            conversions=[
                StageConversion(
                    from_stage=src,
                    to_stage=dst,
                    reached_from=reached[src],
                    reached_to=reached[dst],
                    rate=_rate(reached[dst], reached[src]),
                )
                for src, dst in pairwise(FUNNEL_STAGES)
            ],
            won=won,
            lost=lost,
            win_rate=_rate(won, won + lost),
        )

    async def _current_stage_counts(self, owner_id: uuid.UUID | None) -> dict[LeadStage, int]:
        query = select(Lead.stage, func.count()).group_by(Lead.stage)
        if owner_id is not None:
            query = query.where(Lead.owner_id == owner_id)
        rows = (await self._session.execute(query)).all()
        return {stage: count for stage, count in rows}

    async def _furthest_funnel_index_per_lead(self, owner_id: uuid.UUID | None) -> list[int]:
        funnel_index = case(
            {stage.value: index for stage, index in _FUNNEL_INDEX.items()},
            value=LeadStageEvent.to_stage,
            else_=-1,  # "lost" carries no funnel progress of its own
        )
        query = (
            select(func.max(funnel_index))
            .join(Lead, Lead.id == LeadStageEvent.lead_id)
            .group_by(LeadStageEvent.lead_id)
        )
        if owner_id is not None:
            query = query.where(Lead.owner_id == owner_id)
        return [index for index in await self._session.scalars(query) if index is not None]
