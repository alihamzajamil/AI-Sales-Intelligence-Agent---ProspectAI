from fastapi import APIRouter

from app.api.v1 import (
    agent,
    ai,
    approvals,
    audit,
    auth,
    companies,
    dashboard,
    evaluations,
    follow_ups,
    leads,
    outreach,
    pipeline,
    scoring,
    users,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(companies.router)
api_router.include_router(leads.router)
api_router.include_router(follow_ups.router)
api_router.include_router(pipeline.router)
api_router.include_router(dashboard.router)
api_router.include_router(ai.router)
api_router.include_router(scoring.router)
api_router.include_router(outreach.router)
api_router.include_router(approvals.router)
api_router.include_router(audit.router)
api_router.include_router(agent.router)
api_router.include_router(evaluations.router)
