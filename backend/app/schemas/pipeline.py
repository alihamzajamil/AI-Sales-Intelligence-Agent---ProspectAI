from pydantic import BaseModel

from app.models.enums import LeadStage


class StageCount(BaseModel):
    stage: LeadStage
    count: int


class StageConversion(BaseModel):
    from_stage: LeadStage
    to_stage: LeadStage
    reached_from: int
    reached_to: int
    # None when no lead has reached `from_stage` yet, rather than a misleading 0%.
    rate: float | None


class PipelineSummary(BaseModel):
    total_leads: int
    open_leads: int
    stages: list[StageCount]
    conversions: list[StageConversion]
    won: int
    lost: int
    # Won / (won + lost): closed deals only, so open pipeline doesn't dilute it.
    win_rate: float | None
