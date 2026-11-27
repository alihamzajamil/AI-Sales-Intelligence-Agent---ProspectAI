from typing import Annotated

from fastapi import APIRouter, Cookie, Request, Response, status

from app.api.deps import AuthServiceDep, CurrentUser, RateLimiterDep, SettingsDep, client_ip
from app.core.config import Settings
from app.core.errors import AuthenticationError
from app.core.rate_limit import hashed_key_part
from app.schemas.auth import LoginRequest, TokenResponse
from app.schemas.users import UserRead
from app.services.auth import IssuedSession

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE_NAME = "prospectai_refresh"
# Scoped to the auth routes: the refresh token is never sent with ordinary API calls.
REFRESH_COOKIE_PATH = "/api/v1/auth"

RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)]


def _session_response(
    response: Response, settings: Settings, issued: IssuedSession
) -> TokenResponse:
    # httpOnly keeps the refresh token away from JavaScript (and so from XSS);
    # SameSite=strict stops other sites from triggering a refresh with it (CSRF).
    response.set_cookie(
        REFRESH_COOKIE_NAME,
        issued.refresh_token,
        max_age=settings.refresh_token_ttl_seconds,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return TokenResponse(
        access_token=issued.access_token,
        expires_in=settings.access_token_ttl_seconds,
        user=UserRead.model_validate(issued.user),
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    auth: AuthServiceDep,
    limiter: RateLimiterDep,
    settings: SettingsDep,
) -> TokenResponse:
    window = settings.login_window_seconds
    await limiter.hit(
        f"login:ip:{client_ip(request)}",
        limit=settings.login_attempts_per_ip,
        window_seconds=window,
        fail_open=True,
    )
    await limiter.hit(
        f"login:email:{hashed_key_part(payload.email)}",
        limit=settings.login_attempts_per_email,
        window_seconds=window,
        fail_open=True,
    )
    issued = await auth.login(payload.email, payload.password)
    return _session_response(response, settings, issued)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    response: Response,
    auth: AuthServiceDep,
    limiter: RateLimiterDep,
    settings: SettingsDep,
    refresh_token: RefreshCookie = None,
) -> TokenResponse:
    await limiter.hit(
        f"refresh:ip:{client_ip(request)}",
        limit=settings.refresh_attempts_per_ip,
        window_seconds=settings.login_window_seconds,
        fail_open=True,
    )
    if not refresh_token:
        raise AuthenticationError("No active session.")
    issued = await auth.refresh(refresh_token)
    return _session_response(response, settings, issued)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    auth: AuthServiceDep,
    settings: SettingsDep,
    refresh_token: RefreshCookie = None,
) -> None:
    await auth.logout(refresh_token)
    response.delete_cookie(
        REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="strict",
    )


@router.get("/me", response_model=UserRead)
async def me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)
