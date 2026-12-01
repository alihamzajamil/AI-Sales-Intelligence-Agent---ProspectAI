import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from pydantic_core import to_jsonable_python
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog
from app.models.enums import ActorType


class AuditService:
    """Adds audit entries to the caller's session without committing.

    The entry is committed (or rolled back) together with the change it describes, so the
    audit trail can never claim a change that didn't happen, or miss one that did.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def record(
        self,
        *,
        actor_type: ActorType,
        actor_id: uuid.UUID | None,
        action: str,
        entity_type: str,
        entity_id: uuid.UUID | None = None,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            actor_type=actor_type,
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            # Snapshots contain UUIDs, enums, dates and decimals; normalise them here so no
            # caller has to remember to, and the JSONB column always receives plain JSON.
            before=to_jsonable_python(before),
            after=to_jsonable_python(after),
            # Bound by the request middleware; None for background jobs and scripts.
            request_id=structlog.contextvars.get_contextvars().get("request_id"),
            # When the change happened, not when its transaction began (Postgres now()).
            created_at=datetime.now(UTC),
        )
        self._session.add(entry)
        return entry
