import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.models import Lead, LeadScore, ScoringProfile


class ScoringRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def active_profile(self) -> ScoringProfile | None:
        return await self._session.scalar(
            select(ScoringProfile).where(ScoringProfile.is_active.is_(True))
        )

    async def get_profile(
        self, profile_id: uuid.UUID, *, for_update: bool = False
    ) -> ScoringProfile | None:
        query = select(ScoringProfile).where(ScoringProfile.id == profile_id)
        if for_update:
            query = query.with_for_update().execution_options(populate_existing=True)
        return await self._session.scalar(query)

    async def get_profile_by_name(self, name: str) -> ScoringProfile | None:
        return await self._session.scalar(select(ScoringProfile).where(ScoringProfile.name == name))

    async def list_profiles(self) -> list[ScoringProfile]:
        return list(
            await self._session.scalars(
                select(ScoringProfile).order_by(
                    ScoringProfile.is_active.desc(), ScoringProfile.name
                )
            )
        )

    async def deactivate_all(self) -> None:
        await self._session.execute(
            update(ScoringProfile).where(ScoringProfile.is_active.is_(True)).values(is_active=False)
        )

    def add(self, obj: ScoringProfile | LeadScore) -> None:
        self._session.add(obj)

    async def history(self, lead_id: uuid.UUID, limit: int) -> list[LeadScore]:
        return list(
            await self._session.scalars(
                select(LeadScore)
                .where(LeadScore.lead_id == lead_id)
                .order_by(LeadScore.created_at.desc(), LeadScore.id)
                .limit(limit)
            )
        )

    async def leads_for_bulk(
        self, lead_ids: list[uuid.UUID] | None, *, only_unscored: bool
    ) -> list[Lead]:
        query = select(Lead).options(joinedload(Lead.company)).order_by(Lead.id)
        if lead_ids is not None:
            query = query.where(Lead.id.in_(lead_ids))
        if only_unscored:
            query = query.where(Lead.latest_score.is_(None))
        return list(await self._session.scalars(query))
