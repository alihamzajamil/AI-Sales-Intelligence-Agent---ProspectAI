from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings, get_settings
from app.main import create_app


def _test_database_url(dev_url: str) -> str:
    """Derive the test database URL from the configured one by suffixing `_test`.

    Integration tests migrate the schema up and down, so they must never run against the
    development database. Deriving the name (rather than reading a second variable) means
    a misconfigured environment can't accidentally point tests at real data.
    """
    base, _, name = dev_url.rpartition("/")
    return f"{base}/{name}_test"


def _test_redis_url(dev_url: str) -> str:
    # Redis database 15 is reserved for tests and flushed between them, so rate-limit
    # counters from one test never leak into another (or into the dev database 0).
    base, _, _ = dev_url.rpartition("/")
    return f"{base}/15"


@pytest.fixture(scope="session")
def settings() -> Settings:
    configured = get_settings()
    return configured.model_copy(
        update={
            "environment": "test",
            "log_json": False,
            "database_url": _test_database_url(str(configured.database_url)),
            "redis_url": _test_redis_url(str(configured.redis_url)),
            # httpx won't send Secure cookies to http://test; cookie attributes are still
            # asserted explicitly in the auth tests.
            "refresh_cookie_secure": False,
        }
    )


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """HTTP client without the app lifespan: no database or Redis connections are made,
    so unit tests can run anywhere. Integration tests use `live_client` instead."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


@pytest.fixture
async def live_client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http,
    ):
        yield http
