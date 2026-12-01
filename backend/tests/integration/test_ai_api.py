import json
import uuid

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import BaseModel, SecretStr
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.structured import StructuredLLM
from app.core.config import Settings
from app.core.errors import RateLimitedError, ServiceUnavailableError
from app.core.rate_limit import RateLimiter
from app.models import Company
from app.models.enums import UserRole
from tests.fakes import ScriptedProvider
from tests.integration.factories import login_headers, make_company, make_login_user

pytestmark = pytest.mark.integration


async def test_status_reports_unconfigured_provider_without_secrets(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    await make_company(db_session)

    body = (
        await api_client.get("/api/v1/ai/status", headers=await login_headers(api_client, rep))
    ).json()

    assert body["configured"] is False
    assert body["provider_host"] == "api.openai.com"
    assert body["companies_total"] == 1
    assert body["companies_with_embeddings"] == 0
    assert "key" not in json.dumps(body).lower()


async def test_ai_features_say_not_configured_instead_of_faking(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    admin = await make_login_user(db_session, UserRole.ADMIN)
    await make_company(db_session)

    response = await api_client.post(
        "/api/v1/ai/embeddings/companies", headers=await login_headers(api_client, admin)
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "llm_not_configured"


async def test_semantic_search_falls_back_to_keywords_without_provider(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    await make_company(db_session, name="Invoice Heavy Ltd")

    body = (
        await api_client.get(
            "/api/v1/companies/semantic-search",
            params={"q": "invoice"},
            headers=await login_headers(api_client, rep),
        )
    ).json()

    assert body["mode"] == "lexical"
    assert "needs an AI provider" in body["notice"]
    assert [i["name"] for i in body["items"]] == ["Invoice Heavy Ltd"]
    assert body["items"][0]["similarity"] is None


async def _seed_search_companies(session: AsyncSession) -> dict[str, Company]:
    return {
        "invoices": await make_company(
            session,
            name="Ledger Distribution",
            description="Drowning in invoice and invoice approvals.",
        ),
        "warehouse": await make_company(
            session, name="Northgate Storage", description="Runs a large warehouse network."
        ),
        "school": await make_company(
            session, name="Brookside Academy", description="A private school group."
        ),
    }


async def test_embedding_refresh_and_semantic_ranking(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.llm_provider = ScriptedProvider()
    admin = await make_login_user(db_session, UserRole.ADMIN)
    companies = await _seed_search_companies(db_session)
    headers = await login_headers(api_client, admin)

    refresh = await api_client.post("/api/v1/ai/embeddings/companies", headers=headers)
    assert refresh.status_code == 200, refresh.text
    assert refresh.json()["embedded"] == 3
    assert refresh.json()["remaining_without_embedding"] == 0

    again = await api_client.post("/api/v1/ai/embeddings/companies", headers=headers)
    assert again.json()["embedded"] == 0  # only_missing: nothing left to do

    body = (
        await api_client.get(
            "/api/v1/companies/semantic-search",
            params={"q": "who struggles with invoice processing?", "limit": 2},
            headers=headers,
        )
    ).json()
    assert body["mode"] == "semantic"
    assert body["notice"] is None
    assert body["items"][0]["id"] == str(companies["invoices"].id)
    assert body["items"][0]["similarity"] > body["items"][1]["similarity"]
    assert len(body["items"]) == 2


async def test_only_admins_can_spend_credits_on_embeddings(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.llm_provider = ScriptedProvider()
    manager = await make_login_user(db_session, UserRole.MANAGER)

    response = await api_client.post(
        "/api/v1/ai/embeddings/companies", headers=await login_headers(api_client, manager)
    )

    assert response.status_code == 403


async def test_editing_embedded_fields_clears_the_stale_vector(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.llm_provider = ScriptedProvider()
    admin = await make_login_user(db_session, UserRole.ADMIN)
    company = await make_company(db_session, description="Runs a warehouse.")
    headers = await login_headers(api_client, admin)
    await api_client.post("/api/v1/ai/embeddings/companies", headers=headers)

    await api_client.patch(
        f"/api/v1/companies/{company.id}", json={"sales_notes": "Call in Q1."}, headers=headers
    )
    await db_session.refresh(company)
    assert company.embedding is not None  # sales notes aren't embedded

    await api_client.patch(
        f"/api/v1/companies/{company.id}",
        json={"description": "Now a software company."},
        headers=headers,
    )
    await db_session.refresh(company)
    assert company.embedding is None


async def test_wrong_embedding_size_is_rejected_and_nothing_is_stored(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.llm_provider = ScriptedProvider(embedding_dim=768)
    admin = await make_login_user(db_session, UserRole.ADMIN)
    await make_company(db_session)

    response = await api_client.post(
        "/api/v1/ai/embeddings/companies", headers=await login_headers(api_client, admin)
    )

    assert response.status_code == 502
    assert "768 dimensions" in response.json()["error"]["message"]
    stored = await db_session.scalar(select(func.count(Company.embedding)))
    assert stored == 0


class _Answer(BaseModel):
    ok: bool


async def test_per_user_llm_budget_is_enforced(redis_client: Redis, settings: Settings) -> None:
    limited = settings.model_copy(
        update={"llm_api_key": SecretStr("k"), "llm_calls_per_user_per_hour": 2}
    )
    provider = ScriptedProvider(['{"ok": true}'] * 3)
    llm = StructuredLLM(provider, limited, limiter=RateLimiter(redis_client))
    user_id, other_user = uuid.uuid4(), uuid.uuid4()

    for _ in range(2):
        await llm.generate(task="t", instructions="x", schema=_Answer, user_id=user_id)
    with pytest.raises(RateLimitedError):
        await llm.generate(task="t", instructions="x", schema=_Answer, user_id=user_id)

    # The refused call never reached the provider, and other users are unaffected.
    assert len(provider.requests) == 2
    await llm.generate(task="t", instructions="x", schema=_Answer, user_id=other_user)


async def test_llm_budget_fails_closed_when_redis_is_down(settings: Settings) -> None:
    configured = settings.model_copy(update={"llm_api_key": SecretStr("k")})
    provider = ScriptedProvider(['{"ok": true}'])
    down = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
    try:
        llm = StructuredLLM(provider, configured, limiter=RateLimiter(down))
        with pytest.raises(ServiceUnavailableError):
            await llm.generate(task="t", instructions="x", schema=_Answer, user_id=uuid.uuid4())
    finally:
        await down.aclose()
    assert provider.requests == []  # no spend when the budget can't be checked
