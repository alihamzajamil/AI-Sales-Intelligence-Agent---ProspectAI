import pytest
from httpx import AsyncClient

from app.core.request_context import REQUEST_ID_HEADER, resolve_request_id


def test_generates_id_when_header_missing() -> None:
    request_id = resolve_request_id(None)
    assert len(request_id) == 32
    assert request_id != resolve_request_id(None)


def test_keeps_well_formed_caller_id() -> None:
    assert resolve_request_id("frontend-abc123.42") == "frontend-abc123.42"


@pytest.mark.parametrize(
    "malicious",
    [
        "short",  # too short to be a meaningful correlation ID
        "a" * 129,  # unbounded length would bloat logs
        "abc123\nlevel=error fake log line",  # log injection
        "abc123<script>alert(1)</script>",
        "abc 123 def 456",
    ],
)
def test_replaces_unsafe_caller_id(malicious: str) -> None:
    resolved = resolve_request_id(malicious)
    assert resolved != malicious
    assert len(resolved) == 32


async def test_response_carries_generated_request_id(client: AsyncClient) -> None:
    response = await client.get("/health/live")
    assert response.status_code == 200
    assert len(response.headers[REQUEST_ID_HEADER]) == 32


async def test_response_echoes_caller_request_id(client: AsyncClient) -> None:
    response = await client.get("/health/live", headers={REQUEST_ID_HEADER: "trace-0001-abcd"})
    assert response.headers[REQUEST_ID_HEADER] == "trace-0001-abcd"
