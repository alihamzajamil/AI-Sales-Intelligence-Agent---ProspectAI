from argparse import Namespace
from pathlib import Path

import asyncpg
from alembic.config import Config

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def asyncpg_dsn(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def ensure_test_database(url: str) -> None:
    """Create the test database if needed, refusing anything not named `*_test`."""
    server_url, _, db_name = asyncpg_dsn(url).rpartition("/")
    if not db_name.endswith("_test"):
        raise RuntimeError(f"Refusing to use non-test database {db_name!r} in tests")
    conn = await asyncpg.connect(f"{server_url}/postgres")
    try:
        exists = await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", db_name)
        if not exists:
            # Identifiers can't be bound as parameters; the name was validated above and
            # comes from our own configuration, not user input.
            await conn.execute(f'CREATE DATABASE "{db_name}"')
    finally:
        await conn.close()


def alembic_config(database_url: str) -> Config:
    # Equivalent to `alembic -x database_url=... <command>` on the command line.
    return Config(
        str(BACKEND_ROOT / "alembic.ini"), cmd_opts=Namespace(x=[f"database_url={database_url}"])
    )
