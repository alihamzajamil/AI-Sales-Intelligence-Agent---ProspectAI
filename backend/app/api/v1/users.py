import uuid

from fastapi import APIRouter, status

from app.api.deps import AdminUser, CurrentUser, UserServiceDep
from app.schemas.users import UserCreate, UserRead, UserUpdate

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=list[UserRead])
async def list_users(
    _: CurrentUser, users: UserServiceDep, include_inactive: bool = False
) -> list[UserRead]:
    """Any signed-in user can list colleagues, e.g. to assign a lead to someone."""
    return [
        UserRead.model_validate(u)
        for u in await users.list_users(include_inactive=include_inactive)
    ]


@router.post("", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def create_user(payload: UserCreate, admin: AdminUser, users: UserServiceDep) -> UserRead:
    return UserRead.model_validate(await users.create_user(admin, payload))


@router.patch("/{user_id}", response_model=UserRead)
async def update_user(
    user_id: uuid.UUID, payload: UserUpdate, admin: AdminUser, users: UserServiceDep
) -> UserRead:
    return UserRead.model_validate(await users.update_user(admin, user_id, payload))
