import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, CompanyInsight
from app.models.enums import InsightKind, Provenance, UserRole
from tests.integration.factories import login_headers, make_company, make_lead, make_login_user

pytestmark = pytest.mark.integration

COMPANIES = "/api/v1/companies"


def _payload(**overrides: object) -> dict[str, object]:
    return {
        "name": "Harbor Freight Partners",
        "domain": "https://www.Harbor-Freight.example/about",
        "industry": "Logistics & Supply Chain",
        "employee_count": 850,
        "country": "Ireland",
        "products_services": ["Contract warehousing"],
        **overrides,
    }


async def test_companies_require_authentication(api_client: AsyncClient) -> None:
    assert (await api_client.get(COMPANIES)).status_code == 401


async def test_create_normalises_domain_and_derives_fields(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)

    response = await api_client.post(
        COMPANIES, json=_payload(), headers=await login_headers(api_client, rep)
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["domain"] == "harbor-freight.example"
    assert body["website"] == "https://harbor-freight.example"
    assert body["employee_range"] == "501-1000"
    assert body["data_source"] == "manual"
    assert body["lead_count"] == 0
    audit = await db_session.scalar(select(AuditLog).where(AuditLog.action == "company.created"))
    assert audit is not None and audit.actor_id == rep.id


async def test_duplicate_domain_is_a_conflict(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    await make_company(db_session, domain="harbor-freight.example")

    response = await api_client.post(
        COMPANIES, json=_payload(), headers=await login_headers(api_client, rep)
    )

    assert response.status_code == 409


@pytest.mark.parametrize(
    "overrides",
    [
        {"domain": "not a domain"},
        {"employee_count": 0},
        {"employee_count": 850, "employee_range": "1-10"},
        {"revenue_range": "a lot"},
        {"founded_year": 3000},
        {"website": "javascript:alert(1)"},
        {"name": "Bad\x00Name"},
        {"products_services": ["x"] * 31},
    ],
)
async def test_invalid_company_input_is_rejected(
    api_client: AsyncClient, db_session: AsyncSession, overrides: dict[str, object]
) -> None:
    rep = await make_login_user(db_session)

    response = await api_client.post(
        COMPANIES, json=_payload(**overrides), headers=await login_headers(api_client, rep)
    )

    assert response.status_code == 422


async def test_list_filters_searches_and_counts_leads(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    target = await make_company(
        db_session, name="Keystone Industries", industry="Manufacturing", country="Germany"
    )
    await make_company(db_session, name="Keystone Retail", industry="Retail", country="Germany")
    await make_company(db_session, name="Other Co", industry="Manufacturing", country="France")
    await make_lead(db_session, target)
    await make_lead(db_session, target)
    headers = await login_headers(api_client, rep)

    response = await api_client.get(
        COMPANIES,
        params={"q": "keystone", "industry": "Manufacturing", "country": "Germany"},
        headers=headers,
    )

    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["id"] == str(target.id)
    assert body["items"][0]["lead_count"] == 2


async def test_full_text_search_matches_description(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    await make_company(
        db_session, name="Plain Name Ltd", description="Struggles with manual invoice approvals."
    )

    response = await api_client.get(
        COMPANIES, params={"q": "invoice approval"}, headers=await login_headers(api_client, rep)
    )

    assert [c["name"] for c in response.json()["items"]] == ["Plain Name Ltd"]


async def test_sort_by_lead_count_and_pagination(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    busy = await make_company(db_session)
    quiet = await make_company(db_session)
    for _ in range(3):
        await make_lead(db_session, busy)
    await make_lead(db_session, quiet)
    headers = await login_headers(api_client, rep)

    first = await api_client.get(
        COMPANIES, params={"sort": "-lead_count", "page_size": 1}, headers=headers
    )
    second = await api_client.get(
        COMPANIES, params={"sort": "-lead_count", "page_size": 1, "page": 2}, headers=headers
    )

    assert first.json()["total"] == 2
    assert first.json()["items"][0]["id"] == str(busy.id)
    assert second.json()["items"][0]["id"] == str(quiet.id)


@pytest.mark.parametrize("params", [{"sort": "password"}, {"page_size": 101}, {"page": 0}])
async def test_invalid_list_parameters_are_rejected(
    api_client: AsyncClient, db_session: AsyncSession, params: dict[str, str | int]
) -> None:
    rep = await make_login_user(db_session)
    response = await api_client.get(
        COMPANIES, params=params, headers=await login_headers(api_client, rep)
    )
    assert response.status_code == 422


async def test_detail_separates_dataset_facts_from_ai_insights(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    company = await make_company(db_session)
    db_session.add_all(
        [
            CompanyInsight(
                company_id=company.id,
                kind=InsightKind.CHALLENGE,
                content="Invoices are keyed manually.",
                provenance=Provenance.DATASET,
            ),
            CompanyInsight(
                company_id=company.id,
                kind=InsightKind.BUYING_SIGNAL,
                content="Likely evaluating AP tools.",
                provenance=Provenance.AI_GENERATED,
                model="test-model",
            ),
        ]
    )
    await db_session.flush()

    body = (
        await api_client.get(
            f"{COMPANIES}/{company.id}", headers=await login_headers(api_client, rep)
        )
    ).json()

    assert [i["content"] for i in body["dataset_insights"]] == ["Invoices are keyed manually."]
    assert [i["content"] for i in body["ai_generated_insights"]] == ["Likely evaluating AP tools."]
    assert body["ai_generated_insights"][0]["provenance"] == "ai_generated"


async def test_unknown_company_is_404(api_client: AsyncClient, db_session: AsyncSession) -> None:
    rep = await make_login_user(db_session)
    response = await api_client.get(
        f"{COMPANIES}/{uuid.uuid4()}", headers=await login_headers(api_client, rep)
    )
    assert response.status_code == 404


async def test_reps_cannot_edit_or_delete_shared_companies(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    company = await make_company(db_session)
    headers = await login_headers(api_client, rep)

    edit = await api_client.patch(f"{COMPANIES}/{company.id}", json={"name": "X"}, headers=headers)
    delete = await api_client.delete(f"{COMPANIES}/{company.id}", headers=headers)

    assert edit.status_code == delete.status_code == 403


async def test_manager_update_keeps_range_consistent_and_audits(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    company = await make_company(db_session, employee_count=100, employee_range="51-200")

    response = await api_client.patch(
        f"{COMPANIES}/{company.id}",
        json={"employee_count": 4000, "sales_notes": "Met at a trade show."},
        headers=await login_headers(api_client, manager),
    )

    assert response.status_code == 200
    assert response.json()["employee_range"] == "1001-5000"
    audit = await db_session.scalar(select(AuditLog).where(AuditLog.action == "company.updated"))
    assert audit is not None
    assert audit.before is not None and audit.before["employee_count"] == 100
    assert audit.after is not None and audit.after["employee_count"] == 4000


async def test_company_with_leads_cannot_be_deleted(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    company = await make_company(db_session)
    await make_lead(db_session, company)

    response = await api_client.delete(
        f"{COMPANIES}/{company.id}", headers=await login_headers(api_client, manager)
    )

    assert response.status_code == 409
    assert response.json()["error"]["details"] == {"lead_count": 1}


async def test_manager_deletes_empty_company(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    company = await make_company(db_session)
    headers = await login_headers(api_client, manager)

    assert (
        await api_client.delete(f"{COMPANIES}/{company.id}", headers=headers)
    ).status_code == 204
    assert (await api_client.get(f"{COMPANIES}/{company.id}", headers=headers)).status_code == 404


async def test_facets_list_distinct_values(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    rep = await make_login_user(db_session)
    await make_company(db_session, industry="Manufacturing", country="Germany")
    await make_company(db_session, industry="Manufacturing", country="France")

    body = (
        await api_client.get(f"{COMPANIES}/facets", headers=await login_headers(api_client, rep))
    ).json()

    assert body == {"industries": ["Manufacturing"], "countries": ["France", "Germany"]}
