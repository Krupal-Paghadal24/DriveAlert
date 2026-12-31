from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, validates

from app.config import normalize_email

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

REMINDER_STATUSES = ("pending", "sent", "failed")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "email = lower(trim(email)) AND length(email) > 0",
            name="email_normalized",
        ),
        CheckConstraint(
            "cgpa IS NULL OR (cgpa >= 0 AND cgpa <= 10)",
            name="cgpa_range",
        ),
        CheckConstraint(
            "active_backlogs IS NULL OR active_backlogs >= 0",
            name="active_backlogs_non_negative",
        ),
        CheckConstraint(
            "tenth_pct IS NULL OR (tenth_pct >= 0 AND tenth_pct <= 100)",
            name="tenth_pct_range",
        ),
        CheckConstraint(
            "twelfth_pct IS NULL OR (twelfth_pct >= 0 AND twelfth_pct <= 100)",
            name="twelfth_pct_range",
        ),
        CheckConstraint(
            "grad_pct IS NULL OR (grad_pct >= 0 AND grad_pct <= 100)",
            name="grad_pct_range",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    cgpa: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    active_backlogs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tenth_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    twelfth_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    grad_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        server_default=func.now(),
    )

    @validates("email")
    def _validate_email(self, _key: str, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("email must be a string")
        return normalize_email(value)


class LoginCode(Base):
    __tablename__ = "login_codes"
    __table_args__ = (
        CheckConstraint(
            "email = lower(trim(email)) AND length(email) > 0",
            name="email_normalized",
        ),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        Index("ix_login_codes_email_expires_at", "email", "expires_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        server_default=func.now(),
    )

    @validates("email")
    def _validate_email(self, _key: str, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("email must be a string")
        return normalize_email(value)


class Drive(Base):
    __tablename__ = "drives"
    __table_args__ = (
        CheckConstraint(
            "min_cgpa IS NULL OR (min_cgpa >= 0 AND min_cgpa <= 10)",
            name="min_cgpa_range",
        ),
        CheckConstraint(
            "max_backlogs IS NULL OR max_backlogs >= 0",
            name="max_backlogs_non_negative",
        ),
        CheckConstraint(
            "min_tenth_pct IS NULL OR (min_tenth_pct >= 0 AND min_tenth_pct <= 100)",
            name="min_tenth_pct_range",
        ),
        CheckConstraint(
            "min_twelfth_pct IS NULL OR (min_twelfth_pct >= 0 AND min_twelfth_pct <= 100)",
            name="min_twelfth_pct_range",
        ),
        CheckConstraint(
            "min_grad_pct IS NULL OR (min_grad_pct >= 0 AND min_grad_pct <= 100)",
            name="min_grad_pct_range",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_drives_deadline_at", "deadline_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company: Mapped[str] = mapped_column(String(150), nullable=False)
    role_title: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    apply_link: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    min_cgpa: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    max_backlogs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_tenth_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    min_twelfth_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    min_grad_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )
    created_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    updated_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("user_id", "drive_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    drive_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("drives.id", ondelete="CASCADE"),
        nullable=False,
    )
    applied_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        server_default=func.now(),
    )


class Reminder(Base):
    __tablename__ = "reminders"
    __table_args__ = (
        UniqueConstraint("user_id", "drive_id", "deadline_at"),
        CheckConstraint(
            "status IN ('pending', 'sent', 'failed')",
            name="status_valid",
        ),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        Index("ix_reminders_status_deadline_at", "status", "deadline_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    drive_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("drives.id", ondelete="CASCADE"),
        nullable=False,
    )
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
        server_default="pending",
    )
    attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LoginIpRequest(Base):
    __tablename__ = "login_ip_requests"
    __table_args__ = (
        Index("ix_login_ip_requests_ip_created_at", "ip_address", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        server_default=func.now(),
    )
