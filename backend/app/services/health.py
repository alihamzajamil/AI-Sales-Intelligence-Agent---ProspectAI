import asyncio
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Literal

import structlog
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = structlog.get_logger(__name__)

CheckStatus = Literal["ok", "error"]


@dataclass(frozen=True)
class DependencyCheck:
    name: str
    status: CheckStatus
    latency_ms: float | None = None
    error: str | None = None


async def _timed_check(name: str, probe: Awaitable[object], time_limit: float) -> DependencyCheck:
    loop = asyncio.get_running_loop()
    started = loop.time()
    try:
        await asyncio.wait_for(probe, timeout=time_limit)
    except Exception as exc:  # noqa: BLE001 - any failure means "not ready"; it is logged and reported
        logger.warning("dependency_check_failed", dependency=name, error=repr(exc))
        # Only the exception type is returned to callers; connection strings and hostnames
        # in the message stay in the logs.
        return DependencyCheck(name=name, status="error", error=type(exc).__name__)
    return DependencyCheck(
        name=name, status="ok", latency_ms=round((loop.time() - started) * 1000, 2)
    )


async def _ping_database(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))


class HealthService:
    def __init__(self, engine: AsyncEngine, redis: Redis, timeout_seconds: float) -> None:
        self._engine = engine
        self._redis = redis
        self._timeout = timeout_seconds

    async def check_dependencies(self) -> list[DependencyCheck]:
        return list(
            await asyncio.gather(
                _timed_check("database", _ping_database(self._engine), self._timeout),
                _timed_check("redis", self._redis.ping(), self._timeout),
            )
        )
