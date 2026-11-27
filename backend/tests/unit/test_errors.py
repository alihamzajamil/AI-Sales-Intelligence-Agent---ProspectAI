from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

from app.core.errors import ConflictError, NotFoundError
from app.core.request_context import REQUEST_ID_HEADER


class _Payload(BaseModel):
    email: str
    password: str


@pytest.fixture
async def error_client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    @app.get("/_test/not-found")
    async def not_found() -> None:
        raise NotFoundError("Lead not found.", details={"lead_id": "123"})

    @app.get("/_test/conflict")
    async def conflict() -> None:
        raise ConflictError("Email already exists.")

    @app.post("/_test/validate")
    async def validate(payload: _Payload) -> None:
        return None

    @app.get("/_test/crash")
    async def crash() -> None:
        raise RuntimeError("connection to db.internal:5432 refused")

    # raise_app_exceptions=False lets the 500 handler's response reach the client the
    # way it would in production, instead of re-raising inside the test.
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


async def test_domain_error_uses_envelope(error_client: AsyncClient) -> None:
    response = await error_client.get("/_test/not-found")

    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["message"] == "Lead not found."
    assert error["details"] == {"lead_id": "123"}
    assert error["request_id"] == response.headers[REQUEST_ID_HEADER]


async def test_conflict_maps_to_409(error_client: AsyncClient) -> None:
    response = await error_client.get("/_test/conflict")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


async def test_validation_error_does_not_echo_submitted_values(error_client: AsyncClient) -> None:
    response = await error_client.post(
        "/_test/validate", json={"email": "a@b.example", "password": 12345}
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"][0]["loc"] == ["body", "password"]
    assert "12345" not in response.text


async def test_unknown_route_uses_envelope(error_client: AsyncClient) -> None:
    response = await error_client.get("/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "http_error"


async def test_unexpected_error_hides_internals_but_keeps_request_id(
    error_client: AsyncClient,
) -> None:
    response = await error_client.get(
        "/_test/crash", headers={REQUEST_ID_HEADER: "trace-crash-0001"}
    )

    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "internal_error"
    assert "db.internal" not in response.text
    assert error["request_id"] == "trace-crash-0001"
    assert response.headers[REQUEST_ID_HEADER] == "trace-crash-0001"
