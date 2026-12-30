from __future__ import annotations

import hmac
import logging
import threading
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import get_db
from app.eligibility import as_utc, evaluate_eligibility
from app.email_sender import EmailSendError, EmailSender
from app.models import Application, Drive, LoginCode, Reminder, User, utcnow
from app.security import derive_role

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/reminders", tags=["reminders"])

IST_TZ = timezone(timedelta(hours=5, minutes=30), "IST")

# Serialize claim/update writes in-process when running on SQLite (tests / local dev).
_SQLITE_REMINDER_LOCK = threading.Lock()


class ReminderRunResponse(BaseModel):
    sent: int
    failed: int
    skipped: int
    stopped_due_to_daily_cap: bool


def _is_postgresql(db: Session) -> bool:
    return db.get_bind().dialect.name == "postgresql"


def _utc_day_start(now: datetime) -> datetime:
    utc_now = as_utc(now)
    return utc_now.replace(hour=0, minute=0, second=0, microsecond=0)


def _format_deadline_ist(dt: datetime) -> str:
    ist_dt = as_utc(dt).astimezone(IST_TZ)
    return ist_dt.strftime("%d %b %Y, %I:%M %p IST")


def _emails_sent_today(db: Session, day_start: datetime) -> int:
    login_count = db.execute(
        select(func.count(LoginCode.id)).where(LoginCode.created_at >= day_start)
    ).scalar_one()
    reminder_count = db.execute(
        select(func.count(Reminder.id)).where(
            Reminder.status == "sent",
            Reminder.sent_at >= day_start,
        )
    ).scalar_one()
    return int(login_count) + int(reminder_count)


def _claim_reminder_row(
    db: Session,
    *,
    user_id: int,
    drive_id: int,
    deadline_at: datetime,
    now: datetime,
    stale_cutoff: datetime,
    max_attempts: int,
    daily_cap: int,
) -> tuple[int | None, bool]:
    """Insert or claim a reminder row before sending.

    Returns `(reminder_id, hit_daily_cap)`.
    """
    day_start = _utc_day_start(now)
    if _emails_sent_today(db, day_start) >= daily_cap:
        return None, True

    insert_fn = pg_insert if _is_postgresql(db) else sqlite_insert
    insert_stmt = (
        insert_fn(Reminder)
        .values(
            user_id=user_id,
            drive_id=drive_id,
            deadline_at=deadline_at,
            status="pending",
            attempts=0,
            claimed_at=now,
        )
        .on_conflict_do_nothing(index_elements=["user_id", "drive_id", "deadline_at"])
        .returning(Reminder.id)
    )
    inserted_id = db.execute(insert_stmt).scalar_one_or_none()
    if inserted_id is not None:
        db.commit()
        return int(inserted_id), False

    existing = db.execute(
        select(Reminder).where(
            Reminder.user_id == user_id,
            Reminder.drive_id == drive_id,
            Reminder.deadline_at == deadline_at,
        )
    ).scalar_one_or_none()
    if existing is None or existing.status == "sent" or existing.attempts >= max_attempts:
        db.rollback()
        return None, False

    if existing.status == "failed":
        claimed = db.execute(
            update(Reminder)
            .where(
                Reminder.id == existing.id,
                Reminder.status == "failed",
                Reminder.attempts < max_attempts,
            )
            .values(status="pending", claimed_at=now)
        )
        if claimed.rowcount == 1:
            db.commit()
            return existing.id, False
        db.rollback()
        return None, False

    # Recover rows stuck in pending past stale_cutoff.
    if existing.status == "pending" and (
        existing.claimed_at is None or as_utc(existing.claimed_at) <= stale_cutoff
    ):
        claimed = db.execute(
            update(Reminder)
            .where(
                Reminder.id == existing.id,
                Reminder.status == "pending",
                Reminder.attempts < max_attempts,
                (Reminder.claimed_at.is_(None) | (Reminder.claimed_at <= stale_cutoff)),
            )
            .values(claimed_at=now, attempts=Reminder.attempts + 1)
            .execution_options(synchronize_session=False)
        )
        if claimed.rowcount == 1:
            db.commit()
            return existing.id, False

    db.rollback()
    return None, False


def _claim_with_guard(
    db: Session,
    *,
    user_id: int,
    drive_id: int,
    deadline_at: datetime,
    now: datetime,
    stale_cutoff: datetime,
    max_attempts: int,
    daily_cap: int,
) -> tuple[int | None, bool]:
    if _is_postgresql(db):
        return _claim_reminder_row(
            db,
            user_id=user_id,
            drive_id=drive_id,
            deadline_at=deadline_at,
            now=now,
            stale_cutoff=stale_cutoff,
            max_attempts=max_attempts,
            daily_cap=daily_cap,
        )
    with _SQLITE_REMINDER_LOCK:
        return _claim_reminder_row(
            db,
            user_id=user_id,
            drive_id=drive_id,
            deadline_at=deadline_at,
            now=now,
            stale_cutoff=stale_cutoff,
            max_attempts=max_attempts,
            daily_cap=daily_cap,
        )


def _mark_sent(db: Session, reminder_id: int, sent_at: datetime) -> None:
    def _do() -> None:
        db.execute(
            update(Reminder)
            .where(Reminder.id == reminder_id, Reminder.status == "pending")
            .values(status="sent", sent_at=sent_at)
        )
        db.commit()

    if _is_postgresql(db):
        _do()
    else:
        with _SQLITE_REMINDER_LOCK:
            _do()


def _mark_failed(db: Session, reminder_id: int) -> None:
    def _do() -> None:
        db.execute(
            update(Reminder)
            .where(Reminder.id == reminder_id, Reminder.status == "pending")
            .values(status="failed", attempts=Reminder.attempts + 1)
        )
        db.commit()

    if _is_postgresql(db):
        _do()
    else:
        with _SQLITE_REMINDER_LOCK:
            _do()


@router.post("/send", response_model=ReminderRunResponse)
def send_deadline_reminders(
    request: Request,
    x_reminder_secret: str | None = Header(default=None, alias="X-Reminder-Secret"),
    db: Session = Depends(get_db),
) -> ReminderRunResponse:
    settings: Settings = request.app.state.settings
    expected = (settings.reminder_secret or "").encode("utf-8")
    provided = (x_reminder_secret or "").encode("utf-8")
    if not expected or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized",
        )

    email_sender: EmailSender = request.app.state.email_sender
    now = utcnow()
    horizon = now + timedelta(hours=24)
    stale_cutoff = now - timedelta(minutes=settings.reminder_pending_stale_minutes)

    drives = db.execute(
        select(Drive)
        .where(
            Drive.cancelled_at.is_(None),
            Drive.deadline_at > now,
            Drive.deadline_at <= horizon,
        )
        .order_by(Drive.deadline_at.asc(), Drive.id.asc())
    ).scalars().all()

    if not drives:
        return ReminderRunResponse(sent=0, failed=0, skipped=0, stopped_due_to_daily_cap=False)

    drive_ids = [d.id for d in drives]
    applied_pairs = set(
        db.execute(
            select(Application.user_id, Application.drive_id).where(
                Application.drive_id.in_(drive_ids)
            )
        ).all()
    )
    users = db.execute(select(User).order_by(User.id.asc())).scalars().all()

    sent_count = 0
    failed_count = 0
    skipped_count = 0
    stopped_due_to_daily_cap = False

    for drive in drives:
        deadline_utc = as_utc(drive.deadline_at)
        if drive.cancelled_at is not None or deadline_utc <= now or deadline_utc > horizon:
            continue
        deadline_ist = _format_deadline_ist(deadline_utc)

        for user in users:
            if derive_role(user.email, settings) is None:
                skipped_count += 1
                continue
            if (user.id, drive.id) in applied_pairs:
                skipped_count += 1
                continue

            eligibility = evaluate_eligibility(user, drive)
            if eligibility.status == "ineligible":
                skipped_count += 1
                continue

            reminder_id, hit_cap = _claim_with_guard(
                db,
                user_id=user.id,
                drive_id=drive.id,
                deadline_at=deadline_utc,
                now=now,
                stale_cutoff=stale_cutoff,
                max_attempts=settings.reminder_max_attempts,
                daily_cap=settings.global_daily_email_cap,
            )
            if hit_cap:
                logger.warning(
                    "Daily email cap (%s) reached during reminder run; stopping and leaving remaining reminders for retry",
                    settings.global_daily_email_cap,
                )
                stopped_due_to_daily_cap = True
                break

            if reminder_id is None:
                skipped_count += 1
                continue

            try:
                email_sender.send_drive_reminder(
                    user.email,
                    company=drive.company,
                    role_title=drive.role_title,
                    deadline_ist=deadline_ist,
                    eligibility_status=eligibility.status,
                    reasons=eligibility.reasons,
                )
            except EmailSendError:
                _mark_failed(db, reminder_id)
                failed_count += 1
                logger.warning(
                    "Failed to send reminder id=%s for drive_id=%s",
                    reminder_id,
                    drive.id,
                )
                continue

            _mark_sent(db, reminder_id, utcnow())
            sent_count += 1

        if stopped_due_to_daily_cap:
            break

    return ReminderRunResponse(
        sent=sent_count,
        failed=failed_count,
        skipped=skipped_count,
        stopped_due_to_daily_cap=stopped_due_to_daily_cap,
    )
