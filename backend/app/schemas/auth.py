from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from app.schemas.common import NormalizedEmail
from app.schemas.users import UserRead


class LoginRequest(BaseModel):
    email: NormalizedEmail
    # No minimum length at login: the password policy may change after an account was
    # created, and the login form shouldn't reveal what the policy is.
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - OAuth2 token type, not a secret
    expires_in: int
    user: UserRead
