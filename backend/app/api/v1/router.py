from fastapi import APIRouter

from app.api.v1 import auth, companies, follow_ups, leads, pipeline, users

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(companies.router)
api_router.include_router(leads.router)
api_router.include_router(follow_ups.router)
api_router.include_router(pipeline.router)
