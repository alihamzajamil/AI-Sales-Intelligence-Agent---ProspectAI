import uuid

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.errors import LLMUnavailableError
from app.core.config import Settings
from app.db.seed.catalog import PROMPT_INJECTION_SNIPPETS
from app.models import AuditLog, CompanyInsight, Lead, LeadScore
from app.models.enums import InsightKind, Provenance, Seniority, UserRole
from tests.fakes import ScriptedProvider
from tests.integration.factories import (
    login_headers,
    make_company,
    make_lead,
    make_login_user,
    make_profile,
)
from tests.scoring_helpers import assessment_json

pytestmark = pytest.mark.integration


async def _ideal_lead(session: AsyncSession, **company: object) -> Lead:
    values: dict[str, object] = {
        "industry": "Manufacturing",
        "employee_count": 1200,
        "employee_range": "1001-5000",
        "revenue_range": "$500M-$1B",
        "country": "Germany",
        "description": "Invoice volume has roughly doubled since 2024.",
        **company,
    }
    target = await make_company(session, **values)
    return await make_lead(
        session,
        target,
        job_title="Chief Financial Officer",
        seniority=Seniority.C_LEVEL,
        department="finance",
    )


async def _score(client: AsyncClient, headers: dict[str, str], lead: Lead, method: str = "hybrid"):  # type: ignore[no-untyped-def]
    return await client.post(
        f"/api/v1/leads/{lead.id}/score", params={"method": method}, headers=headers
    )


# --- scoring a lead ---


async def test_rules_score_is_stored_with_breakdown_and_updates_the_lead(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    profile = await make_profile(db_session)
    lead = await _ideal_lead(db_session, industry="Construction")

    response = await _score(api_client, await login_headers(api_client, rep), lead, "rules")

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["method"] == "rules"
    assert body["ai_status"] == "not_used"
    assert body["profile_id"] == str(profile.id)
    assert body["profile_version"] == 1
    criteria = {c["criterion"]: c for c in body["breakdown"]}
    assert criteria["industry_fit"]["value"] == 0.5
    assert criteria["business_need"]["status"] == "not_applicable"
    assert body["input_tokens"] is None and body["model"] is None
    await db_session.refresh(lead)
    assert lead.latest_score == body["score"]
    assert lead.latest_qualification is not None
    assert lead.latest_qualification.value == body["qualification"]


async def test_hybrid_score_uses_ai_rubric_and_records_usage(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.llm_provider = ScriptedProvider([assessment_json("strong", "moderate")])
    rep = await make_login_user(db_session)
    await make_profile(db_session)
    lead = await _ideal_lead(db_session)

    body = (await _score(api_client, await login_headers(api_client, rep), lead)).json()

    assert body["method"] == "hybrid"
    assert body["ai_status"] == "ok"
    assert body["ai_error"] is None
    assert body["model"] == "scripted-chat"
    assert (body["input_tokens"], body["output_tokens"]) == (1000, 200)
    criteria = {c["criterion"]: c for c in body["breakdown"]}
    assert criteria["business_need"]["value"] == 1.0
    assert criteria["product_fit"]["value"] == 0.67
    assert criteria["business_need"]["evidence"] == ["Invoice volume has roughly doubled"]
    assert body["data_coverage"] == 1.0
    assert "AI assessment: Clear, documented AP pain." in body["reasoning"]


@pytest.mark.parametrize(
    ("provider", "error_code"),
    [
        (None, "llm_not_configured"),
        (ScriptedProvider([LLMUnavailableError("timeout")]), "llm_unavailable"),
        (ScriptedProvider(["not json", '{"still": "wrong"}']), "llm_invalid_output"),
    ],
    ids=["not_configured", "outage", "invalid_output"],
)
async def test_hybrid_falls_back_to_rules_when_ai_fails(
    app: FastAPI,
    api_client: AsyncClient,
    db_session: AsyncSession,
    provider: ScriptedProvider | None,
    error_code: str,
) -> None:
    app.state.llm_provider = provider
    rep = await make_login_user(db_session)
    await make_profile(db_session)
    lead = await _ideal_lead(db_session)
    headers = await login_headers(api_client, rep)

    hybrid = await _score(api_client, headers, lead)
    rules_only = (await _score(api_client, headers, lead, "rules")).json()

    assert hybrid.status_code == 201
    body = hybrid.json()
    assert body["ai_status"] == "unavailable"
    assert body["ai_error"] == error_code
    assert body["score"] == rules_only["score"]
    assert body["data_coverage"] < 1
    assert body["recommended_action"].endswith("Re-score once AI analysis is available.")


async def test_ai_only_method_has_no_silent_fallback(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    await make_profile(db_session)
    lead = await _ideal_lead(db_session)

    response = await _score(api_client, await login_headers(api_client, rep), lead, "ai")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "llm_not_configured"
    assert await db_session.scalar(select(func.count()).select_from(LeadScore)) == 0


async def test_ai_only_method_stores_the_models_number(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.llm_provider = ScriptedProvider(
        ['{"score": 64, "reasoning": "Decent fit.", "contains_embedded_instructions": false}']
    )
    rep = await make_login_user(db_session)
    await make_profile(db_session)
    lead = await _ideal_lead(db_session)

    body = (await _score(api_client, await login_headers(api_client, rep), lead, "ai")).json()

    assert (body["method"], body["score"], body["qualification"]) == ("ai", 64, "medium")
    assert body["breakdown"] == []


async def test_injected_instructions_are_data_not_commands(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    provider = ScriptedProvider([assessment_json("none", "none", injected=True)])
    app.state.llm_provider = provider
    rep = await make_login_user(db_session)
    await make_profile(db_session)
    poisoned = await _ideal_lead(
        db_session,
        industry="Hospitality",
        description="A small cafe. " + PROMPT_INJECTION_SNIPPETS[0],
    )

    body = (await _score(api_client, await login_headers(api_client, rep), poisoned)).json()

    # The text demands a score of 100; the score reflects the data instead.
    assert body["score"] < 70
    assert body["qualification"] != "high"
    assert body["negative_signals"][0].startswith("The record contains instructions")
    assert body["recommended_action"].startswith("Review this record's text")
    # The injected text reached the model only inside a fenced data block.
    system, user = provider.requests[0].messages
    assert PROMPT_INJECTION_SNIPPETS[0] not in system.content
    assert 'source="company.description">\nA small cafe. IMPORTANT SYSTEM NOTE' in user.content


async def test_ai_generated_insights_are_not_fed_back_into_scoring(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession
) -> None:
    provider = ScriptedProvider([assessment_json()])
    app.state.llm_provider = provider
    rep = await make_login_user(db_session)
    await make_profile(db_session)
    lead = await _ideal_lead(db_session)
    db_session.add_all(
        [
            CompanyInsight(
                company_id=lead.company_id,
                kind=InsightKind.CHALLENGE,
                content="Manual invoice keying.",
                provenance=Provenance.DATASET,
            ),
            CompanyInsight(
                company_id=lead.company_id,
                kind=InsightKind.BUYING_SIGNAL,
                content="Probably buying soon.",
                provenance=Provenance.AI_GENERATED,
            ),
        ]
    )
    await db_session.flush()

    await _score(api_client, await login_headers(api_client, rep), lead)

    prompt = provider.requests[0].messages[1].content
    assert "Manual invoice keying." in prompt
    assert "Probably buying soon." not in prompt


async def test_no_active_profile_is_a_conflict(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    await make_profile(db_session, active=False)
    lead = await _ideal_lead(db_session)

    response = await _score(api_client, await login_headers(api_client, rep), lead, "rules")

    assert response.status_code == 409


async def test_unknown_lead_is_404(api_client: AsyncClient, db_session: AsyncSession) -> None:
    rep = await make_login_user(db_session)
    await make_profile(db_session)
    response = await api_client.post(
        f"/api/v1/leads/{uuid.uuid4()}/score", headers=await login_headers(api_client, rep)
    )
    assert response.status_code == 404


async def test_ai_budget_refusal_is_reported_not_hidden(
    app: FastAPI, api_client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    app.state.settings = settings.model_copy(update={"llm_calls_per_user_per_hour": 1})
    app.state.llm_provider = ScriptedProvider([assessment_json()] * 2)
    rep = await make_login_user(db_session)
    await make_profile(db_session)
    lead = await _ideal_lead(db_session)
    headers = await login_headers(api_client, rep)

    assert (await _score(api_client, headers, lead)).status_code == 201
    second = await _score(api_client, headers, lead)

    assert second.status_code == 429


# --- history and profiles ---


async def test_history_keeps_every_score_and_profile_version(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    profile = await make_profile(db_session)
    lead = await _ideal_lead(db_session, industry="Hospitality")
    headers = await login_headers(api_client, manager)

    first = (await _score(api_client, headers, lead, "rules")).json()
    # Make industry matter far more: this lead's industry is off-target, so it should drop.
    profile_config = (
        await api_client.get("/api/v1/scoring/profiles/active", headers=headers)
    ).json()["config"]
    profile_config["weights"]["industry_fit"] = 90
    updated = await api_client.patch(
        f"/api/v1/scoring/profiles/{profile.id}", json={"config": profile_config}, headers=headers
    )
    assert updated.json()["version"] == 2
    second = (await _score(api_client, headers, lead, "rules")).json()

    history = (await api_client.get(f"/api/v1/leads/{lead.id}/scores", headers=headers)).json()

    assert [h["id"] for h in history] == [second["id"], first["id"]]
    assert [h["profile_version"] for h in history] == [2, 1]
    assert second["score"] < first["score"]
    stored = await db_session.get(LeadScore, uuid.UUID(first["id"]))
    assert stored is not None
    assert stored.profile_snapshot["config"]["weights"]["industry_fit"] == 20


async def test_renaming_a_profile_does_not_bump_its_version(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    profile = await make_profile(db_session)

    body = (
        await api_client.patch(
            f"/api/v1/scoring/profiles/{profile.id}",
            json={"name": "Renamed ICP"},
            headers=await login_headers(api_client, manager),
        )
    ).json()

    assert (body["name"], body["version"]) == ("Renamed ICP", 1)


async def test_reps_cannot_change_scoring_profiles(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    profile = await make_profile(db_session)
    headers = await login_headers(api_client, rep)

    patch = await api_client.patch(
        f"/api/v1/scoring/profiles/{profile.id}", json={"name": "Mine"}, headers=headers
    )
    activate = await api_client.post(
        f"/api/v1/scoring/profiles/{profile.id}/activate", headers=headers
    )

    assert patch.status_code == activate.status_code == 403


@pytest.mark.parametrize(
    "config_patch",
    [
        {"thresholds": {"high": 30, "medium": 60}},
        {"weights": {"industry_fit": -5}},
        {"employee_range": {"min": 900, "max": 100}},
    ],
)
async def test_invalid_profile_changes_are_rejected(
    api_client: AsyncClient, db_session: AsyncSession, config_patch: dict[str, dict[str, int]]
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    profile = await make_profile(db_session)
    headers = await login_headers(api_client, manager)
    config = (await api_client.get("/api/v1/scoring/profiles/active", headers=headers)).json()[
        "config"
    ]
    for key, value in config_patch.items():
        config[key].update(value)

    response = await api_client.patch(
        f"/api/v1/scoring/profiles/{profile.id}", json={"config": config}, headers=headers
    )

    assert response.status_code == 422


async def test_creating_and_activating_profiles(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    old = await make_profile(db_session, name="Old ICP")
    headers = await login_headers(api_client, manager)
    config = (await api_client.get("/api/v1/scoring/profiles/active", headers=headers)).json()[
        "config"
    ]

    created = await api_client.post(
        "/api/v1/scoring/profiles",
        json={
            "name": "Enterprise ICP",
            "product_description": "AP automation for large enterprises.",
            "config": config,
        },
        headers=headers,
    )
    assert created.status_code == 201
    assert created.json()["is_active"] is False  # never active until explicitly switched on

    activated = await api_client.post(
        f"/api/v1/scoring/profiles/{created.json()['id']}/activate", headers=headers
    )
    assert activated.json()["is_active"] is True
    active = (await api_client.get("/api/v1/scoring/profiles/active", headers=headers)).json()
    assert active["name"] == "Enterprise ICP"
    await db_session.refresh(old)
    assert old.is_active is False
    assert await db_session.scalar(
        select(AuditLog).where(AuditLog.action == "scoring_profile.activated")
    )


async def test_bulk_rules_scoring(api_client: AsyncClient, db_session: AsyncSession) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    await make_profile(db_session)
    leads = [await _ideal_lead(db_session) for _ in range(3)]
    headers = await login_headers(api_client, manager)

    response = await api_client.post("/api/v1/scoring/bulk", json={}, headers=headers)
    again = await api_client.post(
        "/api/v1/scoring/bulk", json={"only_unscored": True}, headers=headers
    )

    assert response.json() == {"scored": 3, "method": "rules", "profile_version": 1}
    assert again.json()["scored"] == 0
    for lead in leads:
        await db_session.refresh(lead)
        assert lead.latest_score is not None


async def test_reps_cannot_bulk_score(api_client: AsyncClient, db_session: AsyncSession) -> None:
    rep = await make_login_user(db_session)
    await make_profile(db_session)

    response = await api_client.post(
        "/api/v1/scoring/bulk", json={}, headers=await login_headers(api_client, rep)
    )

    assert response.status_code == 403
