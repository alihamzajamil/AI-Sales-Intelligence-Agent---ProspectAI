"""Who may change what. Read access to CRM data is team-wide; writes are narrower.

- Admins and managers may modify any lead, company or task.
- Sales reps may modify only leads they own, and tasks on those leads or assigned to them.
  They cannot reassign leads, delete records, edit shared company records or bulk-import.
"""

from app.core.errors import PermissionDeniedError
from app.models import FollowUpTask, Lead, User
from app.models.enums import UserRole

_MANAGING_ROLES = frozenset({UserRole.ADMIN, UserRole.MANAGER})


def is_manager(user: User) -> bool:
    return user.role in _MANAGING_ROLES


def ensure_manager(user: User, action: str) -> None:
    if not is_manager(user):
        raise PermissionDeniedError(f"Only managers and admins can {action}.")


def can_modify_lead(user: User, lead: Lead) -> bool:
    return is_manager(user) or lead.owner_id == user.id


def ensure_can_modify_lead(user: User, lead: Lead) -> None:
    if not can_modify_lead(user, lead):
        raise PermissionDeniedError("You can only change leads assigned to you.")


def ensure_can_modify_task(user: User, task: FollowUpTask, lead: Lead) -> None:
    if is_manager(user) or task.assignee_id == user.id or lead.owner_id == user.id:
        return
    raise PermissionDeniedError("You can only change your own tasks or tasks on your leads.")
