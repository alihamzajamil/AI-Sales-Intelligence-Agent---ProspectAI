import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession
from app.models.enums import TaskStatus
from app.repositories.follow_ups import FollowUpFilters
from app.schemas.common import Page, PageParams
from app.schemas.follow_ups import FollowUpCreate, FollowUpRead, FollowUpSort, FollowUpUpdate
from app.services.follow_ups import FollowUpService, today

router = APIRouter(prefix="/follow-ups", tags=["follow-ups"])


def get_follow_up_service(session: DbSession) -> FollowUpService:
    return FollowUpService(session)


FollowUpServiceDep = Annotated[FollowUpService, Depends(get_follow_up_service)]


@router.get("", response_model=Page[FollowUpRead])
async def list_follow_ups(
    user: CurrentUser,
    tasks: FollowUpServiceDep,
    page: Annotated[PageParams, Depends()],
    lead_id: uuid.UUID | None = None,
    assignee_id: uuid.UUID | None = None,
    mine: Annotated[bool, Query(description="Only tasks assigned to me")] = False,
    status_: Annotated[list[TaskStatus] | None, Query(alias="status")] = None,
    overdue: bool = False,
    due_from: date | None = None,
    due_to: date | None = None,
    sort: FollowUpSort = "due_date",
) -> Page[FollowUpRead]:
    filters = FollowUpFilters(
        lead_id=lead_id,
        assignee_id=user.id if mine else assignee_id,
        statuses=status_ or [],
        overdue_on=today() if overdue else None,
        due_from=due_from,
        due_to=due_to,
    )
    return await tasks.search(filters, sort, page)


@router.post("", response_model=FollowUpRead, status_code=status.HTTP_201_CREATED)
async def create_follow_up(
    payload: FollowUpCreate, user: CurrentUser, tasks: FollowUpServiceDep
) -> FollowUpRead:
    return await tasks.create(user, payload)


@router.patch("/{task_id}", response_model=FollowUpRead)
async def update_follow_up(
    task_id: uuid.UUID, payload: FollowUpUpdate, user: CurrentUser, tasks: FollowUpServiceDep
) -> FollowUpRead:
    return await tasks.update(user, task_id, payload)


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_follow_up(
    task_id: uuid.UUID, user: CurrentUser, tasks: FollowUpServiceDep
) -> None:
    await tasks.delete(user, task_id)
