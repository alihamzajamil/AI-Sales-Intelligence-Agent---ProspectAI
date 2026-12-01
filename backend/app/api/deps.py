"""FastAPI dependencies shared across routers.

Infrastructure objects (engine, session factory, Redis client) are created once in the
application lifespan and stored on `app.state`; these functions expose them to routes so
tests can swap any of them via `app.dependency_overrides`.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import EmbeddingService
from app.ai.provider import LLMProvider
from app.ai.structured import StructuredLLM
from app.core.config import Settings
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.rate_limit import RateLimiter
from app.db.session import session_scope
from app.models import User
from app.models.enums import UserRole
from app.services.auth import AuthService
from app.services.health import HealthService
from app.services.users import UserService


def get_app_settings(request: Request) -> Settings:
    # The settings the app was built with (see create_app), not a fresh global lookup, so
    # an app constructed with custom settings behaves consistently in every route.
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated[Settings, Depends(get_app_settings)]


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    async for session in session_scope(request.app.state.session_factory):
        yield session


DbSession = Annotated[AsyncSession, Depends(get_db_session)]


def get_health_service(request: Request, settings: SettingsDep) -> HealthService:
    return HealthService(
        engine=request.app.state.engine,
        redis=request.app.state.redis,
        timeout_seconds=settings.health_check_timeout_seconds,
    )


def get_rate_limiter(request: Request) -> RateLimiter:
    return RateLimiter(request.app.state.redis)


def get_llm_provider(request: Request) -> LLMProvider | None:
    provider: LLMProvider | None = request.app.state.llm_provider
    return provider


def get_structured_llm(request: Request, settings: SettingsDep) -> StructuredLLM:
    return StructuredLLM(
        get_llm_provider(request), settings, limiter=RateLimiter(request.app.state.redis)
    )


def get_embedding_service(request: Request, settings: SettingsDep) -> EmbeddingService:
    return EmbeddingService(get_llm_provider(request), settings)


StructuredLLMDep = Annotated[StructuredLLM, Depends(get_structured_llm)]
EmbeddingServiceDep = Annotated[EmbeddingService, Depends(get_embedding_service)]


def get_auth_service(session: DbSession, settings: SettingsDep) -> AuthService:
    return AuthService(session, settings)


def get_user_service(session: DbSession) -> UserService:
    return UserService(session)


def client_ip(request: Request) -> str:
    # Uvicorn's --proxy-headers rewrites this from X-Forwarded-For, but only for trusted
    # proxies (FORWARDED_ALLOW_IPS), so clients can't spoof their way past rate limits.
    return request.client.host if request.client else "unknown"


RateLimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
UserServiceDep = Annotated[UserService, Depends(get_user_service)]

# auto_error=False so a missing header produces our standard 401 envelope, not FastAPI's.
_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    auth: AuthServiceDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None:
        raise AuthenticationError("Authentication required.")
    return await auth.authenticate_access_token(credentials.credentials)


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: UserRole) -> Callable[[User], Awaitable[User]]:
    """Dependency factory: the current user, provided they hold one of `roles`."""
    allowed = frozenset(roles)

    async def dependency(user: CurrentUser) -> User:
        if user.role not in allowed:
            raise PermissionDeniedError("You don't have permission to perform this action.")
        return user

    return dependency


AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
