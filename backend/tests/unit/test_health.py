import asyncio

from fastapi import FastAPI
from httpx import AsyncClient

from app.api.deps import get_health_service
from app.services.health import DependencyCheck, _timed_check


class _StubHealthService:
    def __init__(self, checks: list[DependencyCheck]) -> None:
        self._checks = checks

    async def check_dependencies(self) -> list[DependencyCheck]:
        return self._checks


async def test_liveness_needs_no_dependencies(client: AsyncClient) -> None:
    response = await client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_readiness_ok_when_all_dependencies_ok(app: FastAPI, client: AsyncClient) -> None:
    app.dependency_overrides[get_health_service] = lambda: _StubHealthService(
        [
            DependencyCheck("database", "ok", latency_ms=1.0),
            DependencyCheck("redis", "ok", latency_ms=0.5),
        ]
    )

    response = await client.get("/health/ready")

    assert response.status_code == 200
    assert response.json()["status"] == "ready"


async def test_readiness_returns_503_when_a_dependency_fails(
    app: FastAPI, client: AsyncClient
) -> None:
    app.dependency_overrides[get_health_service] = lambda: _StubHealthService(
        [
            DependencyCheck("database", "error", error="ConnectionRefusedError"),
            DependencyCheck("redis", "ok", latency_ms=0.5),
        ]
    )

    response = await client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"][0] == {
        "name": "database",
        "status": "error",
        "latency_ms": None,
        "error": "ConnectionRefusedError",
    }


async def test_check_reports_only_exception_type() -> None:
    async def failing_probe() -> None:
        raise ConnectionRefusedError("postgres://user:secret@db-host:5432 refused")

    result = await _timed_check("database", failing_probe(), time_limit=1.0)

    assert result.status == "error"
    assert result.error == "ConnectionRefusedError"


async def test_check_times_out_on_hung_dependency() -> None:
    result = await _timed_check("redis", asyncio.sleep(5), time_limit=0.05)

    assert result.status == "error"
    assert result.error == "TimeoutError"
