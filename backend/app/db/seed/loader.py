from dataclasses import asdict
from typing import Any

from sqlalchemy import func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import Base
from app.db.seed import catalog
from app.db.seed.generator import SeedData
from app.models import (
    AuditLog,
    Company,
    CompanyInsight,
    FollowUpTask,
    Lead,
    LeadStageEvent,
    SalesPlaybook,
    ScoringProfile,
    User,
)
from app.models.enums import ActorType


class SeedError(Exception):
    pass


async def database_has_data(session: AsyncSession) -> bool:
    for model in (User, Company, Lead):
        if await session.scalar(select(func.count()).select_from(model)):
            return True
    return False


async def reset_database(session: AsyncSession) -> None:
    """Remove all application data (the schema and migration history are kept)."""
    tables = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    await session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


async def load_seed_data(
    session: AsyncSession, data: SeedData, *, password_hash: str
) -> dict[str, int]:
    """Insert the generated records and commit them as one transaction.

    Refuses to run against a database that already holds users, companies or leads, so a
    stray `seed` command can't mix demo data into real data; callers reset explicitly.
    """
    if await database_has_data(session):
        raise SeedError("The database already contains data. Re-run with --reset to replace it.")

    admin = data.users[0]
    rows: list[tuple[type[Base], list[dict[str, Any]]]] = [
        (User, [{**asdict(u), "hashed_password": password_hash} for u in data.users]),
        (Company, [asdict(c) for c in data.companies]),
        (CompanyInsight, [asdict(i) for i in data.insights]),
        (Lead, [asdict(lead) for lead in data.leads]),
        (LeadStageEvent, [asdict(e) for e in data.stage_events]),
        (FollowUpTask, [asdict(t) for t in data.tasks]),
        (
            ScoringProfile,
            [
                {
                    "name": catalog.DEFAULT_SCORING_PROFILE_NAME,
                    "is_active": True,
                    "product_description": catalog.PRODUCT_DESCRIPTION,
                    "config": catalog.DEFAULT_SCORING_CONFIG,
                    "created_by_id": admin.id,
                }
            ],
        ),
        (SalesPlaybook, [{**catalog.DEFAULT_PLAYBOOK, "is_default": True}]),
    ]

    counts: dict[str, int] = {}
    for model, values in rows:
        await session.execute(insert(model), values)
        counts[model.__tablename__] = len(values)

    session.add(
        AuditLog(
            actor_type=ActorType.SYSTEM,
            action="seed.loaded",
            entity_type="database",
            after={"counts": counts},
        )
    )
    await session.commit()
    return counts
