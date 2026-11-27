import uuid

from fastapi import APIRouter

from app.api.deps import CurrentUser, DbSession
from app.schemas.pipeline import PipelineSummary
from app.services.pipeline import PipelineService

router = APIRouter(prefix="/pipeline", tags=["pipeline"])


@router.get("/summary", response_model=PipelineSummary)
async def pipeline_summary(
    user: CurrentUser, session: DbSession, owner_id: uuid.UUID | None = None, mine: bool = False
) -> PipelineSummary:
    """Stage counts, funnel conversion and win rate, optionally for one owner."""
    return await PipelineService(session).summary(owner_id=user.id if mine else owner_id)
