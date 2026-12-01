import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession, StructuredLLMDep
from app.models.enums import ScoringMethod
from app.schemas.scoring import (
    BulkScoreRequest,
    BulkScoreResult,
    LeadScoreRead,
    ScoringProfileCreate,
    ScoringProfileRead,
    ScoringProfileUpdate,
)
from app.services.scoring.profiles import ScoringProfileService
from app.services.scoring.service import ScoringService

router = APIRouter(tags=["scoring"])


def get_scoring_service(session: DbSession, llm: StructuredLLMDep) -> ScoringService:
    return ScoringService(session, llm)


def get_profile_service(session: DbSession) -> ScoringProfileService:
    return ScoringProfileService(session)


ScoringServiceDep = Annotated[ScoringService, Depends(get_scoring_service)]
ProfileServiceDep = Annotated[ScoringProfileService, Depends(get_profile_service)]


@router.post(
    "/leads/{lead_id}/score", response_model=LeadScoreRead, status_code=status.HTTP_201_CREATED
)
async def score_lead(
    lead_id: uuid.UUID,
    user: CurrentUser,
    scoring: ScoringServiceDep,
    method: ScoringMethod = ScoringMethod.HYBRID,
) -> LeadScoreRead:
    """Score a lead with the active profile.

    `hybrid` (default) falls back to rules when the AI provider fails, and says so in
    `ai_status` / `ai_error`. `ai` is the AI-only baseline and has no fallback.
    """
    return await scoring.score_lead(user, lead_id, method)


@router.get("/leads/{lead_id}/scores", response_model=list[LeadScoreRead])
async def lead_score_history(
    lead_id: uuid.UUID,
    _: CurrentUser,
    scoring: ScoringServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[LeadScoreRead]:
    """Every score this lead has had, newest first, for comparison over time."""
    return await scoring.history(lead_id, limit)


@router.post("/scoring/bulk", response_model=BulkScoreResult)
async def bulk_score(
    payload: BulkScoreRequest, user: CurrentUser, scoring: ScoringServiceDep
) -> BulkScoreResult:
    return await scoring.bulk_score(user, payload)


@router.get("/scoring/profiles", response_model=list[ScoringProfileRead])
async def list_profiles(_: CurrentUser, profiles: ProfileServiceDep) -> list[ScoringProfileRead]:
    return await profiles.list()


@router.get("/scoring/profiles/active", response_model=ScoringProfileRead)
async def active_profile(_: CurrentUser, profiles: ProfileServiceDep) -> ScoringProfileRead:
    return await profiles.active()


@router.post(
    "/scoring/profiles", response_model=ScoringProfileRead, status_code=status.HTTP_201_CREATED
)
async def create_profile(
    payload: ScoringProfileCreate, user: CurrentUser, profiles: ProfileServiceDep
) -> ScoringProfileRead:
    return await profiles.create(user, payload)


@router.patch("/scoring/profiles/{profile_id}", response_model=ScoringProfileRead)
async def update_profile(
    profile_id: uuid.UUID,
    payload: ScoringProfileUpdate,
    user: CurrentUser,
    profiles: ProfileServiceDep,
) -> ScoringProfileRead:
    return await profiles.update(user, profile_id, payload)


@router.post("/scoring/profiles/{profile_id}/activate", response_model=ScoringProfileRead)
async def activate_profile(
    profile_id: uuid.UUID, user: CurrentUser, profiles: ProfileServiceDep
) -> ScoringProfileRead:
    return await profiles.activate(user, profile_id)
