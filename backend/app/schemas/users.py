import uuid
from datetime import datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from app.models.enums import UserRole
from app.schemas.common import NormalizedEmail

FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
# Length is the policy that matters most (NIST SP 800-63B); the upper bound stops
# multi-megabyte "passwords" from being used to burn CPU in the hasher.
NewPassword = Annotated[str, StringConstraints(min_length=12, max_length=128)]


class UserSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: UserRole
    is_active: bool
    created_at: datetime


class UserCreate(BaseModel):
    email: NormalizedEmail
    full_name: FullName
    password: NewPassword
    role: UserRole


class UserUpdate(BaseModel):
    full_name: FullName | None = None
    role: UserRole | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _require_a_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        # Omitting a field means "leave unchanged"; an explicit null would try to clear a
        # required column, so it is rejected here as a 422 rather than failing in the DB.
        explicit_nulls = sorted(f for f in self.model_fields_set if getattr(self, f) is None)
        if explicit_nulls:
            raise ValueError(f"fields cannot be null: {', '.join(explicit_nulls)}")
        return self
