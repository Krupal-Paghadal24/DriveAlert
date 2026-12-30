from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal

from app.models import Drive, User

EligibilityStatus = Literal["eligible", "ineligible", "incomplete_profile"]
DriveStatus = Literal["open", "closed", "cancelled"]


def as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _fmt_decimal(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


@dataclass(frozen=True)
class EligibilityResult:
    eligible: bool
    status: EligibilityStatus
    reasons: list[str]


def derive_drive_status(drive: Drive, now: datetime) -> DriveStatus:
    if drive.cancelled_at is not None:
        return "cancelled"
    if as_utc(drive.deadline_at) <= as_utc(now):
        return "closed"
    return "open"


def evaluate_eligibility(user: User, drive: Drive) -> EligibilityResult:
    reasons: list[str] = []
    has_missing = False
    has_failure = False

    if drive.min_cgpa is not None:
        if user.cgpa is None:
            has_missing = True
            reasons.append("CGPA is missing — complete your profile")
        elif user.cgpa < drive.min_cgpa:
            has_failure = True
            reasons.append(
                f"CGPA {_fmt_decimal(user.cgpa)} is below minimum {_fmt_decimal(drive.min_cgpa)}"
            )

    if drive.max_backlogs is not None:
        if user.active_backlogs is None:
            has_missing = True
            reasons.append("Active backlogs is missing — complete your profile")
        elif user.active_backlogs > drive.max_backlogs:
            has_failure = True
            reasons.append(
                f"Active backlogs {user.active_backlogs} exceeds maximum {drive.max_backlogs}"
            )

    pct_checks = (
        ("10th percentage", user.tenth_pct, drive.min_tenth_pct),
        ("12th percentage", user.twelfth_pct, drive.min_twelfth_pct),
        ("Graduation percentage", user.grad_pct, drive.min_grad_pct),
    )
    for label, actual, minimum in pct_checks:
        if minimum is None:
            continue
        if actual is None:
            has_missing = True
            reasons.append(f"{label} is missing — complete your profile")
        elif actual < minimum:
            has_failure = True
            reasons.append(
                f"{label} {_fmt_decimal(actual)}% is below minimum {_fmt_decimal(minimum)}%"
            )

    if has_failure:
        return EligibilityResult(eligible=False, status="ineligible", reasons=reasons)
    if has_missing:
        return EligibilityResult(eligible=False, status="incomplete_profile", reasons=reasons)
    return EligibilityResult(eligible=True, status="eligible", reasons=[])
