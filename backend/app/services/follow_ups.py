import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, PermissionDeniedError, UnprocessableError
from app.models import FollowUpTask, Lead, User
from app.models.enums import ActorType, Origin, TaskStatus
from app.repositories.follow_ups import FollowUpFilters, FollowUpRepository
from app.repositories.leads import LeadRepository
from app.repositories.users import UserRepository
from app.schemas.common import Page, PageParams
from app.schemas.follow_ups import FollowUpCreate, FollowUpRead, FollowUpUpdate, TaskLeadRef
from app.schemas.users import UserSummary
from app.services.access import ensure_can_modify_lead, ensure_can_modify_task, is_manager
from app.services.audit import AuditService

_AUDITED_FIELDS = ("title", "notes", "due_date", "priority", "status", "assignee_id", "lead_id")


def today() -> date:
    return datetime.now(UTC).date()


def to_read(task: FollowUpTask) -> FollowUpRead:
    return FollowUpRead(
        id=task.id,
        title=task.title,
        notes=task.notes,
        due_date=task.due_date,
        priority=task.priority,
        status=task.status,
        origin=task.origin,
        is_overdue=task.status == TaskStatus.OPEN and task.due_date < today(),
        completed_at=task.completed_at,
        created_at=task.created_at,
        updated_at=task.updated_at,
        created_by_id=task.created_by_id,
        assignee=UserSummary.model_validate(task.assignee) if task.assignee else None,
        lead=TaskLeadRef(
            id=task.lead.id,
            first_name=task.lead.first_name,
            last_name=task.lead.last_name,
            company_name=task.lead.company.name,
        ),
    )


def _snapshot(task: FollowUpTask) -> dict[str, Any]:
    return {field: getattr(task, field) for field in _AUDITED_FIELDS}


class FollowUpService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._tasks = FollowUpRepository(session)
        self._leads = LeadRepository(session)
        self._users = UserRepository(session)
        self._audit = AuditService(session)

    async def search(
        self, filters: FollowUpFilters, sort: str, page: PageParams
    ) -> Page[FollowUpRead]:
        tasks, total = await self._tasks.search(filters, sort, page)
        return Page(
            items=[to_read(t) for t in tasks], total=total, page=page.page, page_size=page.page_size
        )

    async def create(
        self, actor: User, data: FollowUpCreate, *, origin: Origin = Origin.MANUAL
    ) -> FollowUpRead:
        task = await self.add(actor, data, origin=origin)
        await self._session.commit()
        return await self._read(task.id)

    async def add(
        self, actor: User, data: FollowUpCreate, *, origin: Origin = Origin.MANUAL
    ) -> FollowUpTask:
        """Create a task without committing, so it can join a larger transaction."""
        lead = await self._leads.get(data.lead_id)
        if lead is None:
            raise UnprocessableError("Lead not found.", details={"field": "lead_id"})
        ensure_can_modify_lead(actor, lead)
        assignee_id = data.assignee_id or actor.id
        await self._ensure_valid_assignee(actor, assignee_id)

        task = FollowUpTask(
            **data.model_dump(exclude={"assignee_id"}),
            assignee_id=assignee_id,
            created_by_id=actor.id,
            origin=origin,
        )
        self._tasks.add(task)
        await self._session.flush()
        self._record(actor, "follow_up.created", task, before=None)
        return task

    async def update(self, actor: User, task_id: uuid.UUID, data: FollowUpUpdate) -> FollowUpRead:
        task, lead = await self._get_with_lead(task_id)
        ensure_can_modify_task(actor, task, lead)
        changes = data.model_dump(include=data.model_fields_set)
        if "assignee_id" in changes and changes["assignee_id"] != task.assignee_id:
            if changes["assignee_id"] is None:
                raise UnprocessableError("A task must have an assignee.")
            await self._ensure_valid_assignee(actor, changes["assignee_id"])

        before = _snapshot(task)
        for name, value in changes.items():
            setattr(task, name, value)
        # completed_at follows status, so reopening a task clears it again.
        if task.status == TaskStatus.DONE and task.completed_at is None:
            task.completed_at = datetime.now(UTC)
        elif task.status != TaskStatus.DONE:
            task.completed_at = None

        self._record(actor, "follow_up.updated", task, before=before)
        await self._session.commit()
        return await self._read(task.id)

    async def delete(self, actor: User, task_id: uuid.UUID) -> None:
        task, lead = await self._get_with_lead(task_id)
        ensure_can_modify_task(actor, task, lead)
        self._record(actor, "follow_up.deleted", task, before=_snapshot(task), after=False)
        await self._tasks.delete(task)
        await self._session.commit()

    async def _get_with_lead(self, task_id: uuid.UUID) -> tuple[FollowUpTask, Lead]:
        task = await self._tasks.get(task_id, for_update=True)
        if task is None:
            raise NotFoundError("Task not found.")
        lead = await self._leads.get(task.lead_id)
        assert lead is not None  # guaranteed by the foreign key
        return task, lead

    async def _ensure_valid_assignee(self, actor: User, assignee_id: uuid.UUID) -> None:
        if assignee_id != actor.id and not is_manager(actor):
            raise PermissionDeniedError("You can only assign tasks to yourself.")
        assignee = await self._users.get(assignee_id)
        if assignee is None or not assignee.is_active:
            raise UnprocessableError(
                "The selected assignee doesn't exist or is inactive.",
                details={"field": "assignee_id"},
            )

    async def _read(self, task_id: uuid.UUID) -> FollowUpRead:
        task = await self._tasks.get_with_relations(task_id)
        assert task is not None
        return to_read(task)

    def _record(
        self,
        actor: User,
        action: str,
        task: FollowUpTask,
        *,
        before: dict[str, Any] | None,
        after: bool = True,
    ) -> None:
        self._audit.record(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action=action,
            entity_type="follow_up_task",
            entity_id=task.id,
            before=before,
            after=_snapshot(task) if after else None,
        )
