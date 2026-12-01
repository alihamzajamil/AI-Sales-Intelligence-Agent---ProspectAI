import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import DbSession, require_roles
from app.models import User
from app.models.enums import UserRole
from app.repositories.audit import AuditFilters, AuditRepository
from app.schemas.approvals import AuditLogRead
from app.schemas.common import Page, PageParams

router = APIRouter(prefix="/audit-logs", tags=["audit"])

ManagerUser = Annotated[User, Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER))]


@router.get("", response_model=Page[AuditLogRead])
async def list_audit_logs(
    _: ManagerUser,
    session: DbSession,
    page: Annotated[PageParams, Depends()],
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    action: Annotated[
        str | None, Query(max_length=100, description="Prefix, e.g. 'approval.'")
    ] = None,
) -> Page[AuditLogRead]:
    """Who changed what, newest first. Managers and admins only."""
    filters = AuditFilters(
        entity_type=entity_type, entity_id=entity_id, actor_id=actor_id, action=action
    )
    entries, total = await AuditRepository(session).search(filters, page)
    return Page(
        items=[AuditLogRead.model_validate(e) for e in entries],
        total=total,
        page=page.page,
        page_size=page.page_size,
    )
