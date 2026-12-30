from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import get_db
from app.models import User
from app.security import Role, create_session_token, derive_role, verify_session_token

SESSION_COOKIE_NAME = "drivealert_session"


@dataclass(frozen=True)
class AuthenticatedUser:
    user: User
    role: Role


def _normalize_origin(value: str) -> str:
    return value.strip().rstrip("/").lower()


def verify_origin(request: Request) -> None:
    """Require an Origin header matching CORS_ORIGINS on browser write requests."""
    settings: Settings = request.app.state.settings
    origin = request.headers.get("origin")
    if not origin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing Origin header",
        )
    allowed = {_normalize_origin(o) for o in settings.cors_origins}
    if _normalize_origin(origin) not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Origin not allowed",
        )


def set_session_cookie(response: Response, user_id: int, settings: Settings) -> None:
    token = create_session_token(
        settings.session_secret,
        user_id,
        settings.session_ttl_seconds,
    )
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> AuthenticatedUser:
    settings: Settings = request.app.state.settings
    token = request.cookies.get(SESSION_COOKIE_NAME)
    user_id = verify_session_token(settings.session_secret, token)
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    # Always re-derive role from current env lists so removals apply immediately.
    role = derive_role(user.email, settings)
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    return AuthenticatedUser(user=user, role=role)


def require_roles(*allowed_roles: Role) -> Callable[..., AuthenticatedUser]:
    allowed = frozenset(allowed_roles)

    def _dependency(
        current: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if current.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return current

    return _dependency
