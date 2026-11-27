"""Minimal valid records for database tests. Each helper flushes, so ids are usable."""

import uuid
from datetime import date

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.passwords import hash_password
from app.models import Company, FollowUpTask, Lead, User
from app.models.enums import DataSource, LeadSource, Origin, Seniority, UserRole


async def make_user(session: AsyncSession, role: UserRole = UserRole.SALES_REP) -> User:
    user = User(
        email=f"user-{uuid.uuid4().hex[:8]}@prospectai.example",
        full_name="Test User",
        hashed_password="not-a-real-hash",
        role=role,
    )
    session.add(user)
    await session.flush()
    return user


async def make_company(session: AsyncSession, **overrides: object) -> Company:
    suffix = uuid.uuid4().hex[:8]
    values: dict[str, object] = {
        "name": f"Test Company {suffix}",
        "domain": f"test-{suffix}.example",
        "industry": "Manufacturing",
        "data_source": DataSource.SYNTHETIC,
        **overrides,
    }
    company = Company(**values)
    session.add(company)
    await session.flush()
    return company


async def make_lead(session: AsyncSession, company: Company, **overrides: object) -> Lead:
    values: dict[str, object] = {
        "first_name": "Ada",
        "last_name": "Lovelace",
        "job_title": "Financial Controller",
        "seniority": Seniority.DIRECTOR,
        "email": f"ada-{uuid.uuid4().hex[:8]}@{company.domain}",
        "company_id": company.id,
        "source": LeadSource.MANUAL,
        **overrides,
    }
    lead = Lead(**values)
    session.add(lead)
    await session.flush()
    return lead


# Hashing is deliberately slow; tests share one hash instead of computing one per user.
TEST_PASSWORD = "correct-horse-battery-staple"
_TEST_PASSWORD_HASH = hash_password(TEST_PASSWORD)


async def make_login_user(
    session: AsyncSession,
    role: UserRole = UserRole.SALES_REP,
    *,
    email: str | None = None,
    is_active: bool = True,
) -> User:
    user = User(
        email=email or f"user-{uuid.uuid4().hex[:8]}@prospectai.example",
        full_name="Test User",
        hashed_password=_TEST_PASSWORD_HASH,
        role=role,
        is_active=is_active,
    )
    session.add(user)
    await session.flush()
    return user


async def login_headers(client: AsyncClient, user: User) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": TEST_PASSWORD}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def make_task(
    session: AsyncSession, lead: Lead, assignee: User | None, **overrides: object
) -> FollowUpTask:
    values: dict[str, object] = {
        "lead_id": lead.id,
        "title": "Follow up",
        "due_date": date.today(),
        "assignee_id": assignee.id if assignee else None,
        "origin": Origin.MANUAL,
        **overrides,
    }
    task = FollowUpTask(**values)
    session.add(task)
    await session.flush()
    return task
