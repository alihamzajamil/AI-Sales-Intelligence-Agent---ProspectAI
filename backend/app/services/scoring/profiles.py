import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.models import ScoringProfile, User
from app.models.enums import ActorType
from app.repositories.scoring import ScoringRepository
from app.schemas.scoring import ScoringProfileCreate, ScoringProfileRead, ScoringProfileUpdate
from app.services.access import ensure_manager
from app.services.audit import AuditService


def _snapshot(profile: ScoringProfile) -> dict[str, Any]:
    return {
        "name": profile.name,
        "version": profile.version,
        "is_active": profile.is_active,
        "product_description": profile.product_description,
        "config": profile.config,
    }


class ScoringProfileService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = ScoringRepository(session)
        self._audit = AuditService(session)

    async def list(self) -> list[ScoringProfileRead]:
        return [ScoringProfileRead.model_validate(p) for p in await self._repo.list_profiles()]

    async def active(self) -> ScoringProfileRead:
        profile = await self._repo.active_profile()
        if profile is None:
            raise NotFoundError("No scoring profile is active.")
        return ScoringProfileRead.model_validate(profile)

    async def create(self, actor: User, data: ScoringProfileCreate) -> ScoringProfileRead:
        ensure_manager(actor, "create scoring profiles")
        if await self._repo.get_profile_by_name(data.name) is not None:
            raise ConflictError("A scoring profile with this name already exists.")
        # New profiles start inactive so a half-finished configuration never scores leads.
        profile = ScoringProfile(
            name=data.name,
            product_description=data.product_description,
            config=data.config.model_dump(mode="json"),
            is_active=False,
            created_by_id=actor.id,
        )
        self._repo.add(profile)
        await self._session.flush()
        self._record(actor, "scoring_profile.created", profile, before=None)
        await self._session.commit()
        return ScoringProfileRead.model_validate(profile)

    async def update(
        self, actor: User, profile_id: uuid.UUID, data: ScoringProfileUpdate
    ) -> ScoringProfileRead:
        ensure_manager(actor, "edit scoring profiles")
        profile = await self._get(profile_id)
        if data.name is not None and data.name != profile.name:
            if await self._repo.get_profile_by_name(data.name) is not None:
                raise ConflictError("A scoring profile with this name already exists.")
            profile.name = data.name

        before = _snapshot(profile)
        changed_definition = False
        if (
            data.product_description is not None
            and data.product_description != profile.product_description
        ):
            profile.product_description = data.product_description
            changed_definition = True
        if data.config is not None:
            new_config = data.config.model_dump(mode="json")
            if new_config != profile.config:
                profile.config = new_config
                changed_definition = True
        # The version identifies a scoring definition; renaming doesn't change how leads
        # are scored, so only definition changes bump it.
        if changed_definition:
            profile.version += 1

        self._record(actor, "scoring_profile.updated", profile, before=before)
        await self._session.commit()
        return ScoringProfileRead.model_validate(profile)

    async def activate(self, actor: User, profile_id: uuid.UUID) -> ScoringProfileRead:
        ensure_manager(actor, "activate scoring profiles")
        profile = await self._get(profile_id)
        if not profile.is_active:
            before = _snapshot(profile)
            # Deactivate first and flush, so the "single active profile" unique index is
            # never violated mid-transaction.
            await self._repo.deactivate_all()
            await self._session.flush()
            profile.is_active = True
            self._record(actor, "scoring_profile.activated", profile, before=before)
            await self._session.commit()
        return ScoringProfileRead.model_validate(profile)

    async def _get(self, profile_id: uuid.UUID) -> ScoringProfile:
        profile = await self._repo.get_profile(profile_id, for_update=True)
        if profile is None:
            raise NotFoundError("Scoring profile not found.")
        return profile

    def _record(
        self, actor: User, action: str, profile: ScoringProfile, *, before: dict[str, Any] | None
    ) -> None:
        self._audit.record(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action=action,
            entity_type="scoring_profile",
            entity_id=profile.id,
            before=before,
            after=_snapshot(profile),
        )
