from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import get_health_service
from app.schemas.health import DependencyStatus, LivenessResponse, ReadinessResponse
from app.services.health import HealthService

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live", response_model=LivenessResponse)
async def liveness() -> LivenessResponse:
    """The process is up and serving requests. Deliberately checks no dependencies, so a
    database outage does not cause an orchestrator to restart healthy API containers."""
    return LivenessResponse()


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
)
async def readiness(
    response: Response,
    health: Annotated[HealthService, Depends(get_health_service)],
) -> ReadinessResponse:
    checks = await health.check_dependencies()
    ready = all(check.status == "ok" for check in checks)
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(
        status="ready" if ready else "not_ready",
        checks=[DependencyStatus(**asdict(check)) for check in checks],
    )
