import asyncio

import asyncpg
import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.base import Base
from tests.integration.db_utils import alembic_config, asyncpg_dsn

pytestmark = pytest.mark.integration


async def _catalog_state(database_url: str) -> tuple[set[str], set[str]]:
    conn = await asyncpg.connect(asyncpg_dsn(database_url))
    try:
        extensions = {r["extname"] for r in await conn.fetch("SELECT extname FROM pg_extension")}
        tables = {
            r["tablename"]
            for r in await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        }
    finally:
        await conn.close()
    return extensions, tables - {"alembic_version"}


# Sync test on purpose: Alembic's env.py runs its own event loop via asyncio.run().
def test_migrations_round_trip(migrated_database_url: str) -> None:
    config = alembic_config(migrated_database_url)
    model_tables = set(Base.metadata.tables)

    extensions, tables = asyncio.run(_catalog_state(migrated_database_url))
    assert {"vector", "pg_trgm"} <= extensions
    assert tables == model_tables

    command.downgrade(config, "base")
    extensions, tables = asyncio.run(_catalog_state(migrated_database_url))
    assert not {"vector", "pg_trgm"} & extensions
    assert tables == set()

    # Upgrading again proves the downgrade left the database clean and re-migratable.
    command.upgrade(config, "head")
    _, tables = asyncio.run(_catalog_state(migrated_database_url))
    assert tables == model_tables


async def test_migrations_match_models(db_engine: AsyncEngine) -> None:
    """Fails when a model changes without a matching migration (the `alembic check` rule)."""

    def diff(connection: Connection) -> list[object]:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        return list(compare_metadata(context, Base.metadata))

    async with db_engine.connect() as connection:
        differences = await connection.run_sync(diff)

    assert differences == []
