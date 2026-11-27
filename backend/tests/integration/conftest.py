import asyncio
from collections.abc import AsyncIterator

import asyncpg
import pytest
from alembic import command
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.deps import get_db_session
from app.core.config import Settings
from tests.integration.db_utils import alembic_config, ensure_test_database


@pytest.fixture(scope="session")
def test_database_url(settings: Settings) -> str:
    url = str(settings.database_url)
    try:
        asyncio.run(ensure_test_database(url))
    except (OSError, asyncpg.PostgresError) as exc:
        pytest.fail(
            "Integration tests need Postgres from Docker Compose "
            f"(`docker compose up -d db redis`): {exc!r}"
        )
    return url


@pytest.fixture(scope="session")
def migrated_database_url(test_database_url: str) -> str:
    # Sync fixture on purpose: Alembic's env.py starts its own event loop.
    command.upgrade(alembic_config(test_database_url), "head")
    return test_database_url


@pytest.fixture(scope="session")
async def db_engine(migrated_database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_database_url, poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A session whose work is always rolled back.

    The outer transaction is never committed; `session.commit()` inside code under test
    only releases a SAVEPOINT. Every test therefore starts from the migrated, empty schema.
    """
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()


@pytest.fixture
async def redis_client(settings: Settings) -> AsyncIterator[Redis]:
    client = Redis.from_url(str(settings.redis_url))
    await client.flushdb()
    yield client
    await client.aclose()


@pytest.fixture
async def api_client(
    app: FastAPI, db_session: AsyncSession, redis_client: Redis
) -> AsyncIterator[AsyncClient]:
    """Client for the real app, with every request sharing the test's rolled-back session."""

    async def _session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_db_session] = _session_override
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http,
    ):
        yield http
    app.dependency_overrides.clear()
