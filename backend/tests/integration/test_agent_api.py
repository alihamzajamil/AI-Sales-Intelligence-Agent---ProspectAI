import uuid
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.agent import get_dispatch
from app.core.config import Settings
from app.models import AgentRun, AgentTraceStep
from app.models.enums import AgentRunStatus, TraceKind, TraceStatus, UserRole
from tests.integration.factories import login_headers, make_login_user

pytestmark = pytest.mark.integration

RUNS = "/api/v1/agent/runs"
OBJECTIVE = "Find finance leaders at German manufacturers with invoice pain."


@pytest.fixture
def dispatched(app: FastAPI) -> Iterator[list[uuid.UUID]]:
    """Records runs handed to the queue instead of sending them to Celery."""
    calls: list[uuid.UUID] = []
    app.dependency_overrides[get_dispatch] = lambda: calls.append
    yield calls


async def test_starting_a_run_queues_it(
    api_client: AsyncClient, db_session: AsyncSession, dispatched: list[uuid.UUID]
) -> None:
    rep = await make_login_user(db_session)

    response = await api_client.post(
        RUNS, json={"objective": OBJECTIVE}, headers=await login_headers(api_client, rep)
    )

    assert response.status_code == 202, response.text
    body = response.json()
    assert (body["status"], body["objective"], body["user_id"]) == (
        "queued",
        OBJECTIVE,
        str(rep.id),
    )
    assert dispatched == [uuid.UUID(body["id"])]


@pytest.mark.parametrize("objective", ["too short", "x" * 2001, "find leads\x00 now please"])
async def test_invalid_objectives_are_rejected(
    api_client: AsyncClient, db_session: AsyncSession, dispatched: list[uuid.UUID], objective: str
) -> None:
    rep = await make_login_user(db_session)

    response = await api_client.post(
        RUNS, json={"objective": objective}, headers=await login_headers(api_client, rep)
    )

    assert response.status_code == 422
    assert dispatched == []


async def test_an_unreachable_queue_fails_the_run_visibly(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    def broken(_: uuid.UUID) -> None:
        raise ConnectionError("broker down")

    app.dependency_overrides[get_dispatch] = lambda: broken
    rep = await make_login_user(db_session)

    response = await api_client.post(
        RUNS, json={"objective": OBJECTIVE}, headers=await login_headers(api_client, rep)
    )

    assert response.status_code == 503
    run = await db_session.scalar(select(AgentRun).where(AgentRun.user_id == rep.id))
    assert run is not None and run.status == AgentRunStatus.FAILED
    assert "queue is unavailable" in (run.error or "")


async def test_concurrent_runs_per_user_are_limited(
    api_client: AsyncClient,
    db_session: AsyncSession,
    dispatched: list[uuid.UUID],
    settings: Settings,
) -> None:
    rep = await make_login_user(db_session)
    headers = await login_headers(api_client, rep)

    for _ in range(settings.agent_max_active_runs_per_user):
        assert (
            await api_client.post(RUNS, json={"objective": OBJECTIVE}, headers=headers)
        ).status_code == 202
    third = await api_client.post(RUNS, json={"objective": OBJECTIVE}, headers=headers)

    assert third.status_code == 429


async def test_runs_per_hour_are_limited(
    app: FastAPI,
    api_client: AsyncClient,
    db_session: AsyncSession,
    dispatched: list[uuid.UUID],
    settings: Settings,
) -> None:
    app.state.settings = settings.model_copy(
        update={"agent_runs_per_user_per_hour": 1, "agent_max_active_runs_per_user": 5}
    )
    rep = await make_login_user(db_session)
    headers = await login_headers(api_client, rep)

    assert (
        await api_client.post(RUNS, json={"objective": OBJECTIVE}, headers=headers)
    ).status_code == 202
    assert (
        await api_client.post(RUNS, json={"objective": OBJECTIVE}, headers=headers)
    ).status_code == 429


async def test_reps_only_see_their_own_runs(
    api_client: AsyncClient, db_session: AsyncSession, dispatched: list[uuid.UUID]
) -> None:
    owner = await make_login_user(db_session)
    other = await make_login_user(db_session)
    manager = await make_login_user(db_session, UserRole.MANAGER)
    run_id = (
        await api_client.post(
            RUNS, json={"objective": OBJECTIVE}, headers=await login_headers(api_client, owner)
        )
    ).json()["id"]
    other_headers = await login_headers(api_client, other)

    assert (await api_client.get(f"{RUNS}/{run_id}", headers=other_headers)).status_code == 404
    assert (
        await api_client.get(f"{RUNS}/{run_id}/trace", headers=other_headers)
    ).status_code == 404
    assert (
        await api_client.post(f"{RUNS}/{run_id}/cancel", headers=other_headers)
    ).status_code == 404
    assert (await api_client.get(RUNS, headers=other_headers)).json()["total"] == 0
    manager_view = await api_client.get(RUNS, headers=await login_headers(api_client, manager))
    assert run_id in {r["id"] for r in manager_view.json()["items"]}


async def test_trace_polling_returns_only_new_steps(
    api_client: AsyncClient, db_session: AsyncSession, dispatched: list[uuid.UUID]
) -> None:
    rep = await make_login_user(db_session)
    headers = await login_headers(api_client, rep)
    run_id = uuid.UUID(
        (await api_client.post(RUNS, json={"objective": OBJECTIVE}, headers=headers)).json()["id"]
    )
    for seq in (1, 2, 3):
        db_session.add(
            AgentTraceStep(
                run_id=run_id,
                seq=seq,
                node="search_candidates",
                kind=TraceKind.TOOL,
                tool_name="search_leads",
                status=TraceStatus.OK,
            )
        )
    await db_session.flush()

    first = (
        await api_client.get(f"{RUNS}/{run_id}/trace", params={"limit": 2}, headers=headers)
    ).json()
    rest = (
        await api_client.get(
            f"{RUNS}/{run_id}/trace", params={"after_seq": first[-1]["seq"]}, headers=headers
        )
    ).json()

    assert [s["seq"] for s in first] == [1, 2]
    assert [s["seq"] for s in rest] == [3]


async def test_cancelling(
    api_client: AsyncClient, db_session: AsyncSession, dispatched: list[uuid.UUID]
) -> None:
    rep = await make_login_user(db_session)
    headers = await login_headers(api_client, rep)
    queued = (await api_client.post(RUNS, json={"objective": OBJECTIVE}, headers=headers)).json()[
        "id"
    ]
    running = (await api_client.post(RUNS, json={"objective": OBJECTIVE}, headers=headers)).json()[
        "id"
    ]
    run = await db_session.get(AgentRun, uuid.UUID(running))
    assert run is not None
    run.status = AgentRunStatus.RUNNING
    await db_session.flush()

    cancelled = (await api_client.post(f"{RUNS}/{queued}/cancel", headers=headers)).json()
    requested = (await api_client.post(f"{RUNS}/{running}/cancel", headers=headers)).json()
    again = await api_client.post(f"{RUNS}/{queued}/cancel", headers=headers)

    assert cancelled["status"] == "cancelled"  # never started: cancelled outright
    assert (requested["status"], requested["cancel_requested_at"] is not None) == ("running", True)
    assert again.status_code == 409
