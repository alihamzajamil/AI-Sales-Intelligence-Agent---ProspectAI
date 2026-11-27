"""Login sessions: password login, refresh-token rotation, reuse detection and logout.

Refresh tokens rotate on every use. Each login starts a token *family*; refreshing
revokes the presented token and issues its replacement in the same family. If a token
that was already rotated is presented again, either the legitimate client or an attacker
holds a stolen copy, and we can't tell which, so the whole family is revoked and the
user must sign in again.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AuthenticationError
from app.core.passwords import hash_password, needs_rehash, verify_password
from app.core.security import (
    InvalidTokenError,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_refresh_token,
)
from app.models import RefreshToken, User
from app.models.enums import ActorType
from app.repositories.users import RefreshTokenRepository, UserRepository
from app.services.audit import AuditService

logger = structlog.get_logger(__name__)

INVALID_CREDENTIALS = "Invalid email or password."
SESSION_ENDED = "Your session has ended. Please sign in again."


@lru_cache(maxsize=1)
def _dummy_password_hash() -> str:
    return hash_password("timing-equalisation-only")


@dataclass(frozen=True)
class IssuedSession:
    user: User
    access_token: str
    access_token_expires_at: datetime
    refresh_token: str
    refresh_token_id: uuid.UUID
    refresh_token_expires_at: datetime


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._users = UserRepository(session)
        self._tokens = RefreshTokenRepository(session)
        self._audit = AuditService(session)

    async def login(self, email: str, password: str) -> IssuedSession:
        user = await self._users.get_by_email(email)
        if user is None:
            # Run a hash comparison anyway so response time doesn't reveal whether the
            # email belongs to an account.
            verify_password(password, _dummy_password_hash())
            raise AuthenticationError(INVALID_CREDENTIALS)
        if not verify_password(password, user.hashed_password) or not user.is_active:
            # Inactive accounts get the same message, so the response doesn't confirm
            # that a deactivated account exists.
            raise AuthenticationError(INVALID_CREDENTIALS)

        if needs_rehash(user.hashed_password):
            user.hashed_password = hash_password(password)

        issued = await self._issue(user, family_id=uuid.uuid4())
        await self._session.commit()
        logger.info("login_succeeded", user_id=str(user.id))
        return issued

    async def refresh(self, raw_token: str) -> IssuedSession:
        now = datetime.now(UTC)
        current = await self._tokens.get_by_hash_for_update(hash_refresh_token(raw_token))
        if current is None:
            raise AuthenticationError(SESSION_ENDED)

        if current.revoked_at is not None:
            # A token revoked by logout simply stops working; a token that was already
            # *rotated* being presented again indicates theft (see module docstring).
            if current.replaced_by_id is not None:
                await self._handle_reuse(current, now)
            raise AuthenticationError(SESSION_ENDED)

        if current.expires_at <= now:
            raise AuthenticationError(SESSION_ENDED)

        user = await self._users.get(current.user_id)
        if user is None or not user.is_active:
            await self._tokens.revoke_family(current.family_id, now)
            await self._session.commit()
            raise AuthenticationError(SESSION_ENDED)

        issued = await self._issue(user, family_id=current.family_id, now=now)
        current.revoked_at = now
        current.replaced_by_id = issued.refresh_token_id
        await self._session.commit()
        return issued

    async def logout(self, raw_token: str | None) -> None:
        """End the session the refresh token belongs to. Unknown tokens are ignored, so
        logout is idempotent and reveals nothing about token validity."""
        if not raw_token:
            return
        token = await self._tokens.get_by_hash_for_update(hash_refresh_token(raw_token))
        if token is not None:
            await self._tokens.revoke_family(token.family_id, datetime.now(UTC))
            await self._session.commit()

    async def authenticate_access_token(self, token: str) -> User:
        try:
            claims = decode_access_token(self._settings, token)
        except InvalidTokenError as exc:
            raise AuthenticationError("Invalid or expired access token.") from exc

        # The user is re-loaded on every request, so deactivation and role changes take
        # effect immediately rather than when the token expires. Authorisation always
        # uses the role from the database, never the (possibly stale) token claim.
        user = await self._users.get(claims.user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("Invalid or expired access token.")
        return user

    async def _handle_reuse(self, token: RefreshToken, now: datetime) -> None:
        revoked = await self._tokens.revoke_family(token.family_id, now)
        self._audit.record(
            actor_type=ActorType.SYSTEM,
            actor_id=None,
            action="auth.refresh_token_reuse_detected",
            entity_type="user",
            entity_id=token.user_id,
            after={"family_id": str(token.family_id), "revoked_tokens": revoked},
        )
        await self._session.commit()
        logger.warning(
            "refresh_token_reuse_detected",
            user_id=str(token.user_id),
            family_id=str(token.family_id),
        )

    async def _issue(
        self, user: User, *, family_id: uuid.UUID, now: datetime | None = None
    ) -> IssuedSession:
        now = now or datetime.now(UTC)
        access_token, access_expires_at = create_access_token(
            self._settings, user_id=user.id, role=user.role, now=now
        )
        raw_refresh = generate_refresh_token()
        refresh_expires_at = now + timedelta(seconds=self._settings.refresh_token_ttl_seconds)
        record = RefreshToken(
            id=uuid.uuid4(),
            user_id=user.id,
            token_hash=hash_refresh_token(raw_refresh),
            family_id=family_id,
            expires_at=refresh_expires_at,
        )
        self._tokens.add(record)
        # Flush now so the row exists before the previous token's `replaced_by_id` points
        # at it; the foreign key is checked immediately, not at commit.
        await self._session.flush()
        return IssuedSession(
            user=user,
            access_token=access_token,
            access_token_expires_at=access_expires_at,
            refresh_token=raw_refresh,
            refresh_token_id=record.id,
            refresh_token_expires_at=refresh_expires_at,
        )
