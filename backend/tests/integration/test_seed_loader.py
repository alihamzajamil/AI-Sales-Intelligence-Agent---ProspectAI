from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.passwords import hash_password, verify_password
from app.db.seed.generator import SeedData, generate_seed_data
from app.db.seed.loader import SeedError, load_seed_data, reset_database
from app.models import (
    AuditLog,
    Company,
    Lead,
    LeadStageEvent,
    SalesPlaybook,
    ScoringProfile,
    User,
)

pytestmark = pytest.mark.integration

DEMO_PASSWORD = "demo-password-for-tests"


@pytest.fixture(scope="module")
def seed_data() -> SeedData:
    return generate_seed_data(seed=42, reference_time=datetime(2026, 11, 27, tzinfo=UTC))


@pytest.fixture(scope="module")
def password_hash() -> str:
    return hash_password(DEMO_PASSWORD)


async def _count(session: AsyncSession, model: type) -> int:
    return await session.scalar(select(func.count()).select_from(model)) or 0


async def test_loads_every_generated_record(
    db_session: AsyncSession, seed_data: SeedData, password_hash: str
) -> None:
    counts = await load_seed_data(db_session, seed_data, password_hash=password_hash)

    assert counts["leads"] == len(seed_data.leads) == await _count(db_session, Lead)
    assert counts["companies"] == await _count(db_session, Company)
    assert counts["lead_stage_events"] == await _count(db_session, LeadStageEvent)
    assert await _count(db_session, ScoringProfile) == 1
    assert await _count(db_session, SalesPlaybook) == 1
    assert await db_session.scalar(select(ScoringProfile.is_active))
    assert await db_session.scalar(select(SalesPlaybook.is_default))

    audit = await db_session.scalar(select(AuditLog).where(AuditLog.action == "seed.loaded"))
    assert audit is not None
    assert audit.after == {"counts": counts}


async def test_demo_users_can_authenticate_with_configured_password(
    db_session: AsyncSession, seed_data: SeedData, password_hash: str
) -> None:
    await load_seed_data(db_session, seed_data, password_hash=password_hash)

    hashes = (await db_session.scalars(select(User.hashed_password))).all()
    assert len(hashes) == len(seed_data.users)
    assert all(verify_password(DEMO_PASSWORD, h) for h in hashes)


async def test_latest_stage_event_matches_current_stage(
    db_session: AsyncSession, seed_data: SeedData, password_hash: str
) -> None:
    await load_seed_data(db_session, seed_data, password_hash=password_hash)

    mismatches = await db_session.scalar(
        text(
            """
            SELECT count(*) FROM leads l
            JOIN LATERAL (
                SELECT to_stage FROM lead_stage_events e
                WHERE e.lead_id = l.id ORDER BY e.created_at DESC, e.seq DESC LIMIT 1
            ) latest ON true
            WHERE latest.to_stage <> l.stage
            """
        )
    )
    assert mismatches == 0


async def test_refuses_to_load_over_existing_data(
    db_session: AsyncSession, seed_data: SeedData, password_hash: str
) -> None:
    await load_seed_data(db_session, seed_data, password_hash=password_hash)

    with pytest.raises(SeedError, match="--reset"):
        await load_seed_data(db_session, seed_data, password_hash=password_hash)


async def test_reset_allows_reloading(
    db_session: AsyncSession, seed_data: SeedData, password_hash: str
) -> None:
    await load_seed_data(db_session, seed_data, password_hash=password_hash)

    await reset_database(db_session)
    assert await _count(db_session, Lead) == 0

    await load_seed_data(db_session, seed_data, password_hash=password_hash)
    assert await _count(db_session, Lead) == len(seed_data.leads)
