import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.integration


async def test_readiness_against_real_dependencies(
    test_database_url: str, live_client: AsyncClient
) -> None:
    response = await live_client.get("/health/ready")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ready"
    assert {check["name"]: check["status"] for check in body["checks"]} == {
        "database": "ok",
        "redis": "ok",
    }
