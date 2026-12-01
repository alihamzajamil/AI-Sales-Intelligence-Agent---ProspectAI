import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError, UnprocessableError
from app.models import Lead, LeadStageEvent, User
from app.models.enums import ActorType, LeadStage, StageChangeSource
from app.repositories.companies import CompanyRepository
from app.repositories.leads import LeadFilters, LeadRepository
from app.repositories.users import UserRepository
from app.schemas.common import Page, PageParams
from app.schemas.leads import (
    BulkAssignOwner,
    BulkDelete,
    BulkLeadAction,
    BulkResult,
    BulkStageUpdate,
    LeadCreate,
    LeadDetail,
    LeadListItem,
    LeadUpdate,
    StageEventRead,
)
from app.services.access import can_modify_lead, ensure_can_modify_lead, ensure_manager
from app.services.audit import AuditService
from app.services.companies import CompanyService
from app.services.firmographics import infer_seniority

_AUDITED_FIELDS = (
    "first_name", "last_name", "job_title", "seniority", "department", "email",
    "linkedin_url", "company_id", "stage", "source", "owner_id", "notes",
)  # fmt: skip


def lead_snapshot(lead: Lead) -> dict[str, Any]:
    return {field: getattr(lead, field) for field in _AUDITED_FIELDS}


def record_stage_change(
    session: AsyncSession,
    lead: Lead,
    to_stage: LeadStage,
    *,
    changed_by: uuid.UUID | None,
    source: StageChangeSource,
) -> LeadStageEvent:
    """Move a lead and append the matching history event.

    The single place stage changes happen, whether from a user, an import or (later) an
    approved AI action, so the pipeline history can't drift from the current stage.
    """
    event = LeadStageEvent(
        lead_id=lead.id,
        from_stage=lead.stage,
        to_stage=to_stage,
        changed_by_id=changed_by,
        source=source,
    )
    if to_stage == LeadStage.CONTACTED:
        lead.last_contacted_at = datetime.now(UTC)
    lead.stage = to_stage
    session.add(event)
    return event


class LeadService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._leads = LeadRepository(session)
        self._companies = CompanyRepository(session)
        self._users = UserRepository(session)
        self._audit = AuditService(session)

    # --- reads ---

    async def search(self, filters: LeadFilters, sort: str, page: PageParams) -> Page[LeadListItem]:
        leads, total = await self._leads.search(filters, sort, page)
        return Page(
            items=[LeadListItem.model_validate(lead) for lead in leads],
            total=total,
            page=page.page,
            page_size=page.page_size,
        )

    async def get_detail(self, lead_id: uuid.UUID) -> LeadDetail:
        lead = await self._leads.get_with_relations(lead_id)
        if lead is None:
            raise NotFoundError("Lead not found.")
        company = await CompanyService(self._session).get_detail(lead.company_id)
        history = await self._leads.stage_history(lead.id)
        summary = LeadListItem.model_validate(lead).model_dump(exclude={"company"})
        return LeadDetail(
            **summary,
            linkedin_url=lead.linkedin_url,
            notes=lead.notes,
            company=company,
            stage_history=[StageEventRead.model_validate(e) for e in history],
        )

    # --- writes ---

    async def create(self, actor: User, data: LeadCreate) -> LeadDetail:
        owner_id = data.owner_id if data.owner_id is not None else actor.id
        if owner_id != actor.id:
            ensure_manager(actor, "assign leads to other people")
        await self._ensure_valid_owner(owner_id)
        if await self._companies.get(data.company_id) is None:
            raise UnprocessableError("Company not found.", details={"field": "company_id"})
        if await self._leads.email_taken(data.email):
            raise ConflictError("A lead with this email already exists.")

        values = data.model_dump(exclude={"stage", "owner_id", "seniority"})
        lead = Lead(
            **values,
            id=uuid.uuid4(),
            stage=LeadStage.NEW,
            owner_id=owner_id,
            seniority=data.seniority or infer_seniority(data.job_title),
        )
        self._leads.add(lead)
        # Every lead's history starts with an event, even when created mid-funnel.
        self._session.add(
            LeadStageEvent(
                lead_id=lead.id,
                from_stage=None,
                to_stage=LeadStage.NEW,
                changed_by_id=actor.id,
                source=StageChangeSource.USER,
            )
        )
        await self._session.flush()
        if data.stage != LeadStage.NEW:
            record_stage_change(
                self._session, lead, data.stage, changed_by=actor.id, source=StageChangeSource.USER
            )
        self._audit_lead(actor, "lead.created", lead, before=None)
        await self._session.commit()
        return await self.get_detail(lead.id)

    async def update(self, actor: User, lead_id: uuid.UUID, data: LeadUpdate) -> LeadDetail:
        lead = await self._get_for_update(lead_id)
        ensure_can_modify_lead(actor, lead)
        changes = data.model_dump(include=data.model_fields_set)

        if "owner_id" in changes and changes["owner_id"] != lead.owner_id:
            ensure_manager(actor, "reassign leads")
            if changes["owner_id"] is not None:
                await self._ensure_valid_owner(changes["owner_id"])
        if "company_id" in changes and await self._companies.get(changes["company_id"]) is None:
            raise UnprocessableError("Company not found.", details={"field": "company_id"})
        if "email" in changes and await self._leads.email_taken(
            changes["email"], excluding=lead.id
        ):
            raise ConflictError("A lead with this email already exists.")

        before = lead_snapshot(lead)
        for name, value in changes.items():
            setattr(lead, name, value)
        if "job_title" in changes and "seniority" not in changes:
            lead.seniority = infer_seniority(lead.job_title)

        self._audit_lead(actor, "lead.updated", lead, before=before)
        await self._session.commit()
        return await self.get_detail(lead.id)

    async def change_stage(self, actor: User, lead_id: uuid.UUID, stage: LeadStage) -> LeadDetail:
        await self.move_stage(actor, lead_id, stage)
        await self._session.commit()
        return await self.get_detail(lead_id)

    async def move_stage(
        self,
        actor: User,
        lead_id: uuid.UUID,
        stage: LeadStage,
        *,
        source: StageChangeSource = StageChangeSource.USER,
    ) -> Lead:
        """Move a lead without committing, so callers can make it part of a larger
        transaction (e.g. executing an approved action)."""
        lead = await self._get_for_update(lead_id)
        ensure_can_modify_lead(actor, lead)
        # Re-selecting the current stage is a no-op rather than an error, which keeps
        # drag-and-drop on the pipeline board forgiving.
        if lead.stage != stage:
            before = lead_snapshot(lead)
            record_stage_change(self._session, lead, stage, changed_by=actor.id, source=source)
            self._audit_lead(actor, "lead.stage_changed", lead, before=before)
        return lead

    async def assign_owner(
        self, actor: User, lead_id: uuid.UUID, owner_id: uuid.UUID | None
    ) -> Lead:
        """Reassign (or unassign) a lead without committing. Managers only."""
        ensure_manager(actor, "reassign leads")
        lead = await self._get_for_update(lead_id)
        if owner_id is not None:
            await self._ensure_valid_owner(owner_id)
        if lead.owner_id != owner_id:
            before = lead_snapshot(lead)
            lead.owner_id = owner_id
            self._audit_lead(actor, "lead.assigned", lead, before=before)
        return lead

    async def delete(self, actor: User, lead_id: uuid.UUID) -> None:
        ensure_manager(actor, "delete leads")
        lead = await self._get_for_update(lead_id)
        self._audit.record(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action="lead.deleted",
            entity_type="lead",
            entity_id=lead.id,
            before=lead_snapshot(lead),
        )
        await self._leads.delete_many([lead.id])
        await self._session.commit()

    async def bulk(self, actor: User, action: BulkLeadAction) -> BulkResult:
        """Apply one action to many leads, all-or-nothing.

        Every lead is locked and checked before anything changes, so a single missing or
        forbidden lead aborts the whole batch instead of leaving it half-applied.
        """
        leads = await self._leads.get_many_for_update(action.lead_ids)
        missing = set(action.lead_ids) - {lead.id for lead in leads}
        if missing:
            raise NotFoundError(
                "Some leads were not found.", details={"missing_ids": sorted(map(str, missing))}
            )

        match action:
            case BulkStageUpdate():
                forbidden = [str(lead.id) for lead in leads if not can_modify_lead(actor, lead)]
                if forbidden:
                    raise PermissionDeniedError(
                        "You can only change leads assigned to you.",
                        details={"forbidden_ids": forbidden},
                    )
                affected = [lead for lead in leads if lead.stage != action.stage]
                for lead in affected:
                    record_stage_change(
                        self._session,
                        lead,
                        action.stage,
                        changed_by=actor.id,
                        source=StageChangeSource.USER,
                    )
                count = len(affected)
            case BulkAssignOwner():
                ensure_manager(actor, "reassign leads")
                if action.owner_id is not None:
                    await self._ensure_valid_owner(action.owner_id)
                for lead in leads:
                    lead.owner_id = action.owner_id
                count = len(leads)
            case BulkDelete():
                ensure_manager(actor, "delete leads")
                count = await self._leads.delete_many(action.lead_ids)

        self._audit.record(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action=f"lead.bulk_{action.action}",
            entity_type="lead",
            after={
                "lead_ids": sorted(map(str, action.lead_ids)),
                "affected": count,
                **action.model_dump(mode="json", exclude={"lead_ids", "action"}),
            },
        )
        await self._session.commit()
        return BulkResult(action=action.action, affected=count)

    # --- helpers ---

    async def _get_for_update(self, lead_id: uuid.UUID) -> Lead:
        lead = await self._leads.get(lead_id, for_update=True)
        if lead is None:
            raise NotFoundError("Lead not found.")
        return lead

    async def _ensure_valid_owner(self, owner_id: uuid.UUID) -> None:
        owner = await self._users.get(owner_id)
        if owner is None or not owner.is_active:
            raise UnprocessableError(
                "The selected owner doesn't exist or is inactive.", details={"field": "owner_id"}
            )

    def _audit_lead(
        self, actor: User, action: str, lead: Lead, *, before: dict[str, Any] | None
    ) -> None:
        self._audit.record(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action=action,
            entity_type="lead",
            entity_id=lead.id,
            before=before,
            after=lead_snapshot(lead),
        )
