import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.passwords import hash_password
from app.models import User
from app.models.enums import ActorType
from app.repositories.users import RefreshTokenRepository, UserRepository
from app.schemas.users import UserCreate, UserUpdate
from app.services.audit import AuditService


def _audit_view(user: User) -> dict[str, object]:
    # Never includes the password hash.
    return {
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role.value,
        "is_active": user.is_active,
    }


class UserService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._users = UserRepository(session)
        self._tokens = RefreshTokenRepository(session)
        self._audit = AuditService(session)

    async def list_users(self, *, include_inactive: bool = False) -> list[User]:
        return await self._users.list(include_inactive=include_inactive)

    async def create_user(self, actor: User, data: UserCreate) -> User:
        if await self._users.get_by_email(data.email) is not None:
            raise ConflictError("A user with this email already exists.")

        user = User(
            email=data.email,
            full_name=data.full_name,
            hashed_password=hash_password(data.password),
            role=data.role,
        )
        self._users.add(user)
        await self._session.flush()
        self._audit.record(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action="user.created",
            entity_type="user",
            entity_id=user.id,
            after=_audit_view(user),
        )
        await self._session.commit()
        return user

    async def update_user(self, actor: User, user_id: uuid.UUID, data: UserUpdate) -> User:
        user = await self._users.get(user_id)
        if user is None:
            raise NotFoundError("User not found.")

        # Guard against an admin locking everyone out by demoting or disabling themselves.
        if user.id == actor.id and (
            (data.role is not None and data.role != user.role) or data.is_active is False
        ):
            raise AppError("You can't change your own role or deactivate your own account.")

        before = _audit_view(user)
        for field in data.model_fields_set:
            setattr(user, field, getattr(data, field))

        if data.is_active is False:
            # Deactivation also ends existing sessions; access tokens are already rejected
            # because the user is re-checked on every request.
            await self._tokens.revoke_all_for_user(user.id, datetime.now(UTC))

        self._audit.record(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action="user.updated",
            entity_type="user",
            entity_id=user.id,
            before=before,
            after=_audit_view(user),
        )
        await self._session.commit()
        return user
