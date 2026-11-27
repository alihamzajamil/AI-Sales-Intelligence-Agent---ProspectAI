from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(
        str(settings.database_url),
        pool_size=settings.database_pool_size,
        # Connections can be dropped by Postgres restarts or idle timeouts; pre-ping
        # turns that into a transparent reconnect instead of a failed request.
        pool_pre_ping=True,
        echo=settings.database_echo,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    # expire_on_commit=False keeps ORM objects readable after commit, which response
    # serialisation relies on in async code (lazy refreshes are not allowed there).
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


async def session_scope(factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    """Yield a session that is rolled back on error and always closed.

    Commits are left to the service layer so that one service call maps to exactly one
    transaction, even when it touches several tables.
    """
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
