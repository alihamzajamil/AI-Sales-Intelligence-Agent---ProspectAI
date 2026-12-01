"""Carry out approved actions through the same services a person would use.

Executors never commit: the approval service runs them inside a savepoint so that a
failure undoes any partial work. Each one re-checks permissions as the approver and
verifies the record still looks the way it did when the action was proposed, because
applying a stale proposal would silently overwrite a newer human decision.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.models import User
from app.models.enums import ActorType, DraftStatus, Origin, StageChangeSource
from app.repositories.leads import LeadRepository
from app.repositories.outreach import OutreachRepository
from app.schemas.approvals import (
    ActionPayload,
    ApproveOutreachDraftPayload,
    AssignLeadPayload,
    BulkQualifyPayload,
    CreateFollowUpPayload,
    UpdateLeadStatusPayload,
)
from app.schemas.follow_ups import FollowUpCreate
from app.services.access import ensure_can_modify_lead, ensure_manager
from app.services.audit import AuditService
from app.services.follow_ups import FollowUpService
from app.services.leads import LeadService


class ActionExecutor:
    def __init__(self, session: AsyncSession, approver: User, *, proposed_by_agent: bool) -> None:
        self._session = session
        self._approver = approver
        self._proposed_by_agent = proposed_by_agent
        self._leads = LeadRepository(session)
        self._lead_service = LeadService(session)

    async def run(self, payload: ActionPayload) -> dict[str, Any]:
        match payload:
            case UpdateLeadStatusPayload():
                return await self._update_lead_status(payload)
            case CreateFollowUpPayload():
                return await self._create_follow_up(payload)
            case AssignLeadPayload():
                return await self._assign_lead(payload)
            case ApproveOutreachDraftPayload():
                return await self._approve_draft(payload)
            case BulkQualifyPayload():
                return await self._bulk_qualify(payload)

    async def _update_lead_status(self, payload: UpdateLeadStatusPayload) -> dict[str, Any]:
        lead = await self._leads.get(payload.lead_id, for_update=True)
        if lead is None:
            raise NotFoundError("The lead no longer exists.")
        if lead.stage != payload.expected_stage:
            raise ConflictError(
                f"The lead is now '{lead.stage.value}', not '{payload.expected_stage.value}' "
                "as when this was proposed; propose the change again if it still applies.",
                details={"current_stage": lead.stage.value},
            )
        await self._lead_service.move_stage(
            self._approver, lead.id, payload.to_stage, source=StageChangeSource.APPROVED_ACTION
        )
        return {
            "lead_id": str(lead.id),
            "from_stage": payload.expected_stage.value,
            "to_stage": payload.to_stage.value,
        }

    async def _create_follow_up(self, payload: CreateFollowUpPayload) -> dict[str, Any]:
        task = await FollowUpService(self._session).add(
            self._approver,
            FollowUpCreate(
                lead_id=payload.lead_id,
                title=payload.title,
                due_date=payload.due_date,
                priority=payload.priority,
                notes=payload.notes,
                assignee_id=payload.assignee_id,
            ),
            origin=Origin.AGENT if self._proposed_by_agent else Origin.MANUAL,
        )
        return {"task_id": str(task.id), "lead_id": str(payload.lead_id)}

    async def _assign_lead(self, payload: AssignLeadPayload) -> dict[str, Any]:
        lead = await self._leads.get(payload.lead_id, for_update=True)
        if lead is None:
            raise NotFoundError("The lead no longer exists.")
        if lead.owner_id != payload.expected_owner_id:
            raise ConflictError(
                "The lead has been reassigned since this was proposed.",
                details={"current_owner_id": str(lead.owner_id) if lead.owner_id else None},
            )
        await self._lead_service.assign_owner(self._approver, lead.id, payload.owner_id)
        return {
            "lead_id": str(lead.id),
            "owner_id": str(payload.owner_id) if payload.owner_id else None,
        }

    async def _approve_draft(self, payload: ApproveOutreachDraftPayload) -> dict[str, Any]:
        draft = await OutreachRepository(self._session).get(payload.draft_id, for_update=True)
        if draft is None:
            raise NotFoundError("The draft no longer exists.")
        if draft.status != DraftStatus.PENDING_APPROVAL:
            raise ConflictError(f"The draft is '{draft.status.value}', not awaiting approval.")
        lead = await self._leads.get(draft.lead_id)
        assert lead is not None
        ensure_can_modify_lead(self._approver, lead)
        draft.status = DraftStatus.APPROVED
        draft.approved_by_id = self._approver.id
        draft.approved_at = datetime.now(UTC)
        AuditService(self._session).record(
            actor_type=ActorType.USER,
            actor_id=self._approver.id,
            action="outreach_draft.approved",
            entity_type="outreach_draft",
            entity_id=draft.id,
            after={"status": draft.status},
        )
        return {"draft_id": str(draft.id)}

    async def _bulk_qualify(self, payload: BulkQualifyPayload) -> dict[str, Any]:
        """Move every listed lead that is still in `from_stage`; report the rest.

        Skipping (rather than failing) is deliberate here: in a list of many leads, one
        that a rep already moved shouldn't block qualifying the others.
        """
        ensure_manager(self._approver, "approve bulk qualification")
        locked = {
            lead.id: lead
            for lead in await self._leads.get_many_for_update(i.lead_id for i in payload.items)
        }
        moved: list[str] = []
        skipped: list[dict[str, str]] = []
        for item in payload.items:
            lead = locked.get(item.lead_id)
            if lead is None:
                skipped.append({"lead_id": str(item.lead_id), "reason": "deleted"})
            elif lead.stage != payload.from_stage:
                skipped.append({"lead_id": str(lead.id), "reason": f"now {lead.stage.value}"})
            else:
                await self._lead_service.move_stage(
                    self._approver,
                    lead.id,
                    payload.to_stage,
                    source=StageChangeSource.APPROVED_ACTION,
                )
                moved.append(str(lead.id))
        return {"moved": moved, "skipped": skipped}
