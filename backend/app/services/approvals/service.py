"""The approval state machine.

    pending_approval --approve--> approved --execute--> executed | failed
    pending_approval --reject---> rejected

Every decision locks the request row and only acts on `pending_approval`, which is what
makes rejected requests impossible to execute and stops two approvers from executing the
same action twice. Approval and execution happen in one transaction: if anything goes
wrong outside the executor, the request stays pending and nothing is changed.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.errors import (
    AppError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    UnprocessableError,
)
from app.models import ApprovalRequest, Lead, User
from app.models.enums import (
    ActorType,
    ApprovalActionType,
    ApprovalStatus,
    DraftStatus,
    LeadStage,
)
from app.repositories.approvals import ApprovalFilters, ApprovalRepository
from app.repositories.leads import LeadRepository
from app.repositories.outreach import OutreachRepository
from app.schemas.approvals import (
    ActionPayload,
    ApprovalDetail,
    ApprovalLeadRef,
    ApprovalRead,
    ApproveOutreachDraftPayload,
    AuditEntry,
    BulkQualifyPayload,
    BulkQualifyProposalRequest,
    QualifyItem,
    parse_payload,
)
from app.schemas.common import Page, PageParams
from app.services.access import ensure_manager, is_manager
from app.services.approvals.executors import ActionExecutor
from app.services.audit import AuditService

logger = structlog.get_logger(__name__)

# Actions a sales rep may decide on, provided the lead is theirs. Reassignment and bulk
# changes always need a manager, matching what reps can do directly.
_REP_DECIDABLE = frozenset(
    {
        ApprovalActionType.UPDATE_LEAD_STATUS,
        ApprovalActionType.CREATE_FOLLOW_UP,
        ApprovalActionType.APPROVE_OUTREACH_DRAFT,
    }
)


def _lead_id(action: ActionPayload) -> uuid.UUID | None:
    return getattr(action, "lead_id", None)


class ApprovalService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._requests = ApprovalRepository(session)
        self._leads = LeadRepository(session)
        self._audit = AuditService(session)

    # --- proposing (used by the agent and by AI-assisted features) ---

    async def propose(
        self,
        action: ActionPayload,
        *,
        explanation: str,
        requested_by: User | None = None,
        agent_run_id: uuid.UUID | None = None,
    ) -> ApprovalRequest:
        """Record a proposed action as pending_approval. Does not commit.

        Identical pending proposals are returned rather than duplicated, so an agent that
        retries a step can't flood the approval queue.
        """
        if requested_by is None and agent_run_id is None:
            raise ValueError("a proposal needs a requesting user or agent run")
        payload = action.model_dump(mode="json", exclude={"action_type"})
        existing = await self._requests.find_pending_duplicate(action.action_type, payload)
        if existing is not None:
            return existing

        lead_id = await self._target_lead_id(action)
        request = ApprovalRequest(
            id=uuid.uuid4(),
            action_type=action.action_type,
            status=ApprovalStatus.PENDING_APPROVAL,
            payload=payload,
            explanation=explanation,
            lead_id=lead_id,
            requested_by_user_id=requested_by.id if requested_by else None,
            agent_run_id=agent_run_id,
            created_at=datetime.now(UTC),
        )
        self._requests.add(request)
        await self._session.flush()
        self._audit.record(
            actor_type=ActorType.AGENT if agent_run_id else ActorType.USER,
            actor_id=requested_by.id if requested_by else agent_run_id,
            action="approval.proposed",
            entity_type="approval_request",
            entity_id=request.id,
            after={
                "action_type": action.action_type,
                "payload": payload,
                "explanation": explanation,
            },
        )
        return request

    async def propose_bulk_qualify(
        self, actor: User, request: BulkQualifyProposalRequest
    ) -> ApprovalDetail:
        """Propose qualifying new leads whose latest score clears `min_score`."""
        ensure_manager(actor, "propose bulk qualification")
        leads = list(
            await self._session.scalars(
                select(Lead)
                .where(Lead.stage == LeadStage.NEW, Lead.latest_score >= request.min_score)
                .order_by(Lead.latest_score.desc(), Lead.id)
                .limit(request.limit)
            )
        )
        if not leads:
            raise UnprocessableError(f"No new leads currently score {request.min_score} or more.")
        action = BulkQualifyPayload(
            items=[
                QualifyItem(
                    lead_id=lead.id,
                    score=lead.latest_score or 0,
                    reason=f"Latest score {lead.latest_score} ({lead.latest_qualification})",
                )
                for lead in leads
            ]
        )
        proposal = await self.propose(
            action,
            explanation=(
                f"{len(leads)} new leads score {request.min_score} or more under the active "
                "scoring profile. Moving them to 'qualified' puts them in reps' working queue."
            ),
            requested_by=actor,
        )
        await self._session.commit()
        return await self.get_detail(actor, proposal.id)

    # --- reading ---

    async def search(
        self, actor: User, filters: ApprovalFilters, sort: str, page: PageParams
    ) -> Page[ApprovalRead]:
        requests, total = await self._requests.search(filters, sort, page)
        return Page(
            items=[self._to_read(actor, r) for r in requests],
            total=total,
            page=page.page,
            page_size=page.page_size,
        )

    async def get_detail(self, actor: User, request_id: uuid.UUID) -> ApprovalDetail:
        request = await self._requests.get_with_lead(request_id)
        if request is None:
            raise NotFoundError("Approval request not found.")
        history = await self._requests.history(request.id)
        return ApprovalDetail(
            **self._to_read(actor, request).model_dump(),
            history=[AuditEntry.model_validate(h) for h in history],
            item_leads=await self._item_leads(request),
        )

    async def _item_leads(self, request: ApprovalRequest) -> list[ApprovalLeadRef]:
        """Resolve the leads a bulk proposal names, in payload order."""
        if request.action_type != ApprovalActionType.BULK_QUALIFY:
            return []
        try:
            ids = [
                item.lead_id for item in BulkQualifyPayload.model_validate(request.payload).items
            ]
        except ValidationError:
            return []  # an altered payload is reported by approve(); don't fail the read
        leads = {
            lead.id: lead
            for lead in await self._session.scalars(
                select(Lead).where(Lead.id.in_(ids)).options(joinedload(Lead.company))
            )
        }
        return [self._lead_ref(leads[i]) for i in ids if i in leads]

    @staticmethod
    def _lead_ref(lead: Lead) -> ApprovalLeadRef:
        return ApprovalLeadRef(
            id=lead.id,
            first_name=lead.first_name,
            last_name=lead.last_name,
            company_name=lead.company.name,
            stage=lead.stage,
        )

    # --- deciding ---

    async def approve(self, actor: User, request_id: uuid.UUID, note: str | None) -> ApprovalDetail:
        request = await self._lock_pending(actor, request_id)
        try:
            action = parse_payload(request.action_type, request.payload)
        except ValidationError as exc:
            # Stored payloads are validated when proposed, so this means the row was
            # altered afterwards. Refuse to act on it; the reviewer can still reject it.
            raise UnprocessableError(
                "This request's stored action is invalid and can't be executed; reject it."
            ) from exc
        now = datetime.now(UTC)
        request.status = ApprovalStatus.APPROVED
        request.decided_by_id = actor.id
        request.decided_at = now
        request.decision_note = note
        await self._session.flush()
        self._record(actor, "approval.approved", request, {"note": note})

        executor = ActionExecutor(
            self._session, actor, proposed_by_agent=request.agent_run_id is not None
        )
        try:
            # The savepoint undoes any partial work if the action fails part-way.
            async with self._session.begin_nested():
                result = await executor.run(action)
        except AppError as exc:
            # A domain failure (stale record, permission, missing target) is an outcome
            # worth recording. Anything else is a bug: it propagates, the whole
            # transaction rolls back, and the request stays pending.
            request.status = ApprovalStatus.FAILED
            request.execution_result = {
                "ok": False,
                "error": exc.code,
                "message": exc.message,
                "details": exc.details,
            }
            logger.warning("approval_execution_failed", request_id=str(request.id), error=exc.code)
            self._record(actor, "approval.failed", request, request.execution_result)
        else:
            request.status = ApprovalStatus.EXECUTED
            request.execution_result = {"ok": True, **result}
            self._record(actor, "approval.executed", request, request.execution_result)
        request.executed_at = datetime.now(UTC)
        await self._session.commit()
        return await self.get_detail(actor, request.id)

    async def reject(self, actor: User, request_id: uuid.UUID, note: str | None) -> ApprovalDetail:
        request = await self._lock_pending(actor, request_id)
        request.status = ApprovalStatus.REJECTED
        request.decided_by_id = actor.id
        request.decided_at = datetime.now(UTC)
        request.decision_note = note
        if request.action_type == ApprovalActionType.APPROVE_OUTREACH_DRAFT:
            # Rejecting the proposal rejects the draft it was for.
            action = parse_payload(request.action_type, request.payload)
            assert isinstance(action, ApproveOutreachDraftPayload)
            draft = await OutreachRepository(self._session).get(action.draft_id, for_update=True)
            if draft is not None and draft.status == DraftStatus.PENDING_APPROVAL:
                draft.status = DraftStatus.REJECTED
        self._record(actor, "approval.rejected", request, {"note": note})
        await self._session.commit()
        return await self.get_detail(actor, request.id)

    # --- helpers ---

    async def _lock_pending(self, actor: User, request_id: uuid.UUID) -> ApprovalRequest:
        request = await self._requests.get(request_id, for_update=True)
        if request is None:
            raise NotFoundError("Approval request not found.")
        if request.status != ApprovalStatus.PENDING_APPROVAL:
            raise ConflictError(
                f"This request is already {request.status.value} and can't be decided again.",
                details={"status": request.status.value},
            )
        lead = await self._leads.get(request.lead_id) if request.lead_id else None
        if not self._can_decide(actor, request, lead):
            raise PermissionDeniedError("You can't decide on this request.")
        return request

    @staticmethod
    def _can_decide(actor: User, request: ApprovalRequest, lead: Lead | None) -> bool:
        if request.status != ApprovalStatus.PENDING_APPROVAL:
            return False
        if is_manager(actor):
            return True
        return (
            request.action_type in _REP_DECIDABLE and lead is not None and lead.owner_id == actor.id
        )

    async def _target_lead_id(self, action: ActionPayload) -> uuid.UUID | None:
        """Check the proposal's target exists and return the lead it concerns.

        Draft approvals name a draft rather than a lead, so the lead is taken from the
        draft: without it, the lead's owner couldn't decide and the UI couldn't show it.
        """
        if isinstance(action, ApproveOutreachDraftPayload):
            draft = await OutreachRepository(self._session).get(action.draft_id)
            if draft is None or draft.status != DraftStatus.PENDING_APPROVAL:
                raise UnprocessableError("Only drafts awaiting approval can be proposed.")
            return draft.lead_id
        lead_id = _lead_id(action)
        if lead_id is not None and await self._leads.get(lead_id) is None:
            raise UnprocessableError("The proposal refers to a lead that doesn't exist.")
        return lead_id

    def _to_read(self, actor: User, request: ApprovalRequest) -> ApprovalRead:
        lead = request.lead
        return ApprovalRead(
            id=request.id,
            action_type=request.action_type,
            status=request.status,
            payload=request.payload,
            explanation=request.explanation,
            lead=self._lead_ref(lead) if lead else None,
            requested_by_user_id=request.requested_by_user_id,
            agent_run_id=request.agent_run_id,
            decided_by_id=request.decided_by_id,
            decided_at=request.decided_at,
            decision_note=request.decision_note,
            executed_at=request.executed_at,
            execution_result=request.execution_result,
            can_decide=self._can_decide(actor, request, lead),
            created_at=request.created_at,
            updated_at=request.updated_at,
        )

    def _record(
        self, actor: User, action: str, request: ApprovalRequest, after: dict[str, Any]
    ) -> None:
        self._audit.record(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action=action,
            entity_type="approval_request",
            entity_id=request.id,
            after={"status": request.status, **after},
        )
