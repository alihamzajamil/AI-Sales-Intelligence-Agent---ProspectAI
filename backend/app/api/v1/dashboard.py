from fastapi import APIRouter

from app.api.deps import CurrentUser, DbSession
from app.schemas.dashboard import DashboardSummary
from app.services.dashboard import DashboardService
from app.services.follow_ups import today

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummary)
async def dashboard_summary(user: CurrentUser, session: DbSession) -> DashboardSummary:
    """Headline CRM and AI numbers plus the latest AI activity, team-wide."""
    return await DashboardService(session).summary(today=today())
