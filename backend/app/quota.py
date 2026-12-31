from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import LoginCode, Reminder


def count_emails_sent_today(db: Session, day_start: datetime) -> int:
    """Return the shared daily total of login code emails and sent reminder emails."""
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
