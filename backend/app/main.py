from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from app.ai.provider import LLMProvider, OpenAICompatibleProvider
from app.api import health
from app.api.v1.router import api_router
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.request_context import REQUEST_ID_HEADER, RequestContextMiddleware
from app.db.session import create_engine, create_session_factory

logger = structlog.get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, json_output=settings.log_json)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Creating clients is lazy (no connection is opened here), so the API can start
        # while Postgres or Redis are still coming up; /health/ready reports when they are.
        engine = create_engine(settings)
        redis = Redis.from_url(str(settings.redis_url))
        app.state.engine = engine
        app.state.session_factory = create_session_factory(engine)
        app.state.redis = redis
        # No key means AI features answer "not configured" instead of failing at startup:
        # the CRM is fully usable without an LLM.
        llm: LLMProvider | None = (
            OpenAICompatibleProvider(settings) if settings.llm_configured else None
        )
        app.state.llm_provider = llm
        logger.info(
            "startup",
            environment=settings.environment,
            llm_configured=llm is not None,
            llm_model=settings.llm_model if llm else None,
        )
        try:
            yield
        finally:
            if llm is not None:
                await llm.aclose()
            await redis.aclose()
            await engine.dispose()
            logger.info("shutdown")

    app = FastAPI(
        title=f"{settings.app_name} API",
        version="0.1.0",
        lifespan=lifespan,
        # Interactive docs are useful everywhere except a public production deployment.
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
    )
    app.state.settings = settings

    # Middleware added last runs first: request context must wrap CORS so that even
    # rejected preflight requests are logged with a request ID.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", REQUEST_ID_HEADER],
        expose_headers=[REQUEST_ID_HEADER],
    )
    app.add_middleware(RequestContextMiddleware)

    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(api_router)
    return app
