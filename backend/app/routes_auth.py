from __future__ import annotations

import hashlib
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.auth import (
    AuthenticatedUser,
    clear_session_cookie,
    get_current_user,
    set_session_cookie,
    verify_origin,
)
from app.config import Settings
from app.db import get_db
from app.email_sender import EmailSendError, EmailSender
from app.models import LoginCode, LoginIpRequest, User, utcnow
from app.quota import count_emails_sent_today
from app.schemas import (
    CurrentUserResponse,
    GenericMessageResponse,
    RequestCodeRequest,
    VerifyCodeRequest,
)
from app.security import (
    clean_email_input,
    derive_role,
    extract_client_ip,
    generate_login_code,
    hash_login_code,
    verify_login_code_hash,
)

GENERIC_REQUEST_CODE_MESSAGE = (
    "If this email is eligible, a 6-digit login code has been sent."
)
INVALID_CODE_MESSAGE = "Invalid or expired code"

router = APIRouter(prefix="/auth", tags=["auth"])

# SQLite does not support advisory locks or SELECT ... FOR UPDATE, so serialize
# critical sections in-process when running on SQLite (tests / local dev).
_SQLITE_AUTH_LOCK = threading.Lock()


def _advisory_lock_key(label: str) -> int:
    digest = hashlib.sha256(label.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _utc_day_start(now: datetime) -> datetime:
    utc_now = _as_utc(now)
    return utc_now.replace(hour=0, minute=0, second=0, microsecond=0)


def _is_postgresql(db: Session) -> bool:
    bind = db.get_bind()
    return bind.dialect.name == "postgresql"


@contextmanager
def _ip_limit_guard(db: Session, client_ip: str):
    if _is_postgresql(db):
        db.execute(select(func.pg_advisory_xact_lock(_advisory_lock_key(f"drivealert:ip:{client_ip}"))))
        yield
    else:
        with _SQLITE_AUTH_LOCK:
            yield


@contextmanager
def _request_code_guard(db: Session, email: str):
    if _is_postgresql(db):
        # Always acquire global lock before per-email lock to avoid deadlocks.
        db.execute(select(func.pg_advisory_xact_lock(_advisory_lock_key("drivealert:email:global"))))
        db.execute(select(func.pg_advisory_xact_lock(_advisory_lock_key(f"drivealert:email:{email}"))))
        yield
    else:
        with _SQLITE_AUTH_LOCK:
            yield


@contextmanager
def _verify_code_guard(db: Session, email: str):
    if _is_postgresql(db):
        db.execute(select(func.pg_advisory_xact_lock(_advisory_lock_key(f"drivealert:verify:{email}"))))
        yield
    else:
        with _SQLITE_AUTH_LOCK:
            yield


def _build_user_response(current: AuthenticatedUser) -> CurrentUserResponse:
    user = current.user
    return CurrentUserResponse(
        id=user.id,
        email=user.email,
        name=user.name,
        role=current.role,
        cgpa=user.cgpa,
        active_backlogs=user.active_backlogs,
        tenth_pct=user.tenth_pct,
        twelfth_pct=user.twelfth_pct,
        grad_pct=user.grad_pct,
        created_at=_as_utc(user.created_at),
    )


@router.post(
    "/request-code",
    response_model=GenericMessageResponse,
    dependencies=[Depends(verify_origin)],
)
def request_code(
    payload: RequestCodeRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> GenericMessageResponse:
    settings: Settings = request.app.state.settings
    email_sender: EmailSender = request.app.state.email_sender

    now = utcnow()
    client_ip = extract_client_ip(
        request.client.host if request.client else None,
        request.headers.get("x-forwarded-for"),
        settings.trusted_proxy_count,
    )
    ip_window_cutoff = now - timedelta(seconds=settings.login_ip_window_seconds)
    with _ip_limit_guard(db, client_ip):
        ip_recent_count = db.execute(
            select(func.count(LoginIpRequest.id)).where(
                LoginIpRequest.ip_address == client_ip,
                LoginIpRequest.created_at > ip_window_cutoff,
            )
        ).scalar_one()
        if ip_recent_count >= settings.login_ip_max_requests:
            db.rollback()
            return GenericMessageResponse(message=GENERIC_REQUEST_CODE_MESSAGE)
        db.add(LoginIpRequest(ip_address=client_ip, created_at=now))
        db.commit()

    email = clean_email_input(payload.email)
    role = derive_role(email, settings) if email is not None else None
    if email is None or role is None:
        return GenericMessageResponse(message=GENERIC_REQUEST_CODE_MESSAGE)

    day_start = _utc_day_start(now)
    cooldown_cutoff = now - timedelta(seconds=settings.login_code_cooldown_seconds)
    raw_code: str | None = None
    login_code_id: int | None = None

    with _request_code_guard(db, email):
        global_today_count = count_emails_sent_today(db, day_start)
        if global_today_count >= settings.global_daily_email_cap:
            db.rollback()
            return GenericMessageResponse(message=GENERIC_REQUEST_CODE_MESSAGE)

        recent_id = db.execute(
            select(LoginCode.id)
            .where(LoginCode.email == email, LoginCode.created_at > cooldown_cutoff)
            .limit(1)
        ).scalar_one_or_none()
        if recent_id is not None:
            db.rollback()
            return GenericMessageResponse(message=GENERIC_REQUEST_CODE_MESSAGE)

        email_today_count = db.execute(
            select(func.count(LoginCode.id)).where(
                LoginCode.email == email, LoginCode.created_at >= day_start
            )
        ).scalar_one()
        if email_today_count >= settings.login_code_daily_limit_per_email:
            db.rollback()
            return GenericMessageResponse(message=GENERIC_REQUEST_CODE_MESSAGE)

        # Invalidate any previously active code for this email.
        db.execute(
            update(LoginCode)
            .where(LoginCode.email == email, LoginCode.used_at.is_(None))
            .values(used_at=now)
        )

        raw_code = generate_login_code()
        code_row = LoginCode(
            email=email,
            code_hash=hash_login_code(settings.session_secret, email, raw_code),
            expires_at=now + timedelta(minutes=settings.login_code_ttl_minutes),
            attempts=0,
            created_at=now,
        )
        db.add(code_row)
        db.commit()
        db.refresh(code_row)
        login_code_id = code_row.id

    # Send email outside the DB lock so a slow Brevo call cannot stall other users.
    try:
        email_sender.send_login_code(email, raw_code, settings.login_code_ttl_minutes)
    except EmailSendError:
        db.execute(
            update(LoginCode)
            .where(LoginCode.id == login_code_id, LoginCode.used_at.is_(None))
            .values(used_at=utcnow())
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to send login code right now. Please try again shortly.",
        ) from None

    return GenericMessageResponse(message=GENERIC_REQUEST_CODE_MESSAGE)


@router.post(
    "/verify-code",
    response_model=CurrentUserResponse,
    dependencies=[Depends(verify_origin)],
)
def verify_code(
    payload: VerifyCodeRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> CurrentUserResponse:
    settings: Settings = request.app.state.settings

    email = clean_email_input(payload.email)
    role = derive_role(email, settings) if email is not None else None
    if email is None or role is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=INVALID_CODE_MESSAGE,
        )

    now = utcnow()
    user: User | None = None

    with _verify_code_guard(db, email):
        stmt = (
            select(LoginCode)
            .where(LoginCode.email == email)
            .order_by(LoginCode.created_at.desc(), LoginCode.id.desc())
            .limit(1)
        )
        if _is_postgresql(db):
            stmt = stmt.with_for_update()

        code_row = db.execute(stmt).scalar_one_or_none()
        if (
            code_row is None
            or code_row.used_at is not None
            or _as_utc(code_row.expires_at) <= now
            or code_row.attempts >= settings.login_code_max_attempts
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=INVALID_CODE_MESSAGE,
            )

        if not verify_login_code_hash(
            settings.session_secret, email, payload.code, code_row.code_hash
        ):
            db.execute(
                update(LoginCode)
                .where(LoginCode.id == code_row.id)
                .values(attempts=LoginCode.attempts + 1)
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=INVALID_CODE_MESSAGE,
            )

        claim = db.execute(
            update(LoginCode)
            .where(
                LoginCode.id == code_row.id,
                LoginCode.used_at.is_(None),
                LoginCode.attempts < settings.login_code_max_attempts,
            )
            .values(used_at=now)
        )
        if claim.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=INVALID_CODE_MESSAGE,
            )

        user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is None:
            user = User(email=email)
            db.add(user)

        db.commit()
        db.refresh(user)

    set_session_cookie(response, user.id, settings)
    return _build_user_response(AuthenticatedUser(user=user, role=role))


@router.get("/me", response_model=CurrentUserResponse)
def current_user(
    current: AuthenticatedUser = Depends(get_current_user),
) -> CurrentUserResponse:
    return _build_user_response(current)


@router.post(
    "/logout",
    response_model=GenericMessageResponse,
    dependencies=[Depends(verify_origin)],
)
def logout(request: Request, response: Response) -> GenericMessageResponse:
    settings: Settings = request.app.state.settings
    clear_session_cookie(response, settings)
    return GenericMessageResponse(message="Logged out")
