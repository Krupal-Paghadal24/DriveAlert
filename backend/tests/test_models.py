from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import Application, Drive, LoginCode, Reminder, User


def _create_user(db_session, email: str = "202512001@dau.ac.in", **kwargs) -> User:
    user = User(email=email, **kwargs)
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def _create_drive(db_session, owner_id: int, **kwargs) -> Drive:
    deadline = kwargs.pop(
        "deadline_at", datetime.now(timezone.utc) + timedelta(days=2)
    )
    drive = Drive(
        company=kwargs.pop("company", "Acme"),
        role_title=kwargs.pop("role_title", "Backend Intern"),
        deadline_at=deadline,
        created_by=kwargs.pop("created_by", owner_id),
        updated_by=kwargs.pop("updated_by", owner_id),
        **kwargs,
    )
    db_session.add(drive)
    db_session.commit()
    db_session.refresh(drive)
    return drive


def test_user_email_trimmed_and_lowercased_on_orm_save(db_session):
    user = _create_user(db_session, email="  202512001@DAU.AC.IN  ")
    assert user.email == "202512001@dau.ac.in"
    assert user.created_at is not None


def test_login_code_email_trimmed_and_lowercased_on_orm_save(db_session):
    code = LoginCode(
        email="  202512002@DAU.AC.IN ",
        code_hash="hashed-value",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    db_session.add(code)
    db_session.commit()
    db_session.refresh(code)
    assert code.email == "202512002@dau.ac.in"
    assert code.attempts == 0


@pytest.mark.parametrize("bad_email", ["UPPER@dau.ac.in", " trim@dau.ac.in", "trim@dau.ac.in ", ""])
def test_users_db_check_rejects_unnormalized_email(db_session, bad_email: str):
    with pytest.raises(IntegrityError):
        db_session.execute(
            text("INSERT INTO users (email) VALUES (:email)"),
            {"email": bad_email},
        )
        db_session.commit()
    db_session.rollback()


@pytest.mark.parametrize("bad_email", ["UPPER@dau.ac.in", " trim@dau.ac.in", ""])
def test_login_codes_db_check_rejects_unnormalized_email(db_session, bad_email: str):
    expires = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    with pytest.raises(IntegrityError):
        db_session.execute(
            text(
                "INSERT INTO login_codes (email, code_hash, expires_at, attempts) "
                "VALUES (:email, 'hash', :expires_at, 0)"
            ),
            {"email": bad_email, "expires_at": expires},
        )
        db_session.commit()
    db_session.rollback()


def test_duplicate_user_email_rejected_after_normalization(db_session):
    _create_user(db_session, email="202512001@dau.ac.in")
    with pytest.raises(IntegrityError):
        _create_user(db_session, email=" 202512001@DAU.AC.IN ")
    db_session.rollback()


def test_user_boundary_values_allowed(db_session):
    low = _create_user(
        db_session,
        email="202512001@dau.ac.in",
        cgpa=Decimal("0"),
        active_backlogs=0,
        tenth_pct=Decimal("0"),
        twelfth_pct=Decimal("0"),
        grad_pct=Decimal("0"),
    )
    high = _create_user(
        db_session,
        email="202512002@dau.ac.in",
        cgpa=Decimal("10"),
        active_backlogs=3,
        tenth_pct=Decimal("100"),
        twelfth_pct=Decimal("100"),
        grad_pct=Decimal("100"),
    )
    empty = _create_user(
        db_session,
        email="202512003@dau.ac.in",
        cgpa=None,
        active_backlogs=None,
        tenth_pct=None,
        twelfth_pct=None,
        grad_pct=None,
    )
    assert low.cgpa == Decimal("0.00")
    assert high.cgpa == Decimal("10.00")
    assert empty.cgpa is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("cgpa", Decimal("-0.01")),
        ("cgpa", Decimal("10.01")),
        ("active_backlogs", -1),
        ("tenth_pct", Decimal("-0.01")),
        ("tenth_pct", Decimal("100.01")),
        ("twelfth_pct", Decimal("-1")),
        ("twelfth_pct", Decimal("101")),
        ("grad_pct", Decimal("-0.5")),
        ("grad_pct", Decimal("100.5")),
    ],
)
def test_user_out_of_range_values_rejected(db_session, field: str, value):
    with pytest.raises(IntegrityError):
        _create_user(db_session, email="202512010@dau.ac.in", **{field: value})
    db_session.rollback()


def test_login_code_negative_attempts_rejected(db_session):
    with pytest.raises(IntegrityError):
        db_session.add(
            LoginCode(
                email="202512001@dau.ac.in",
                code_hash="hash",
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
                attempts=-1,
            )
        )
        db_session.commit()
    db_session.rollback()


def test_drive_boundary_values_and_version_check(db_session):
    owner = _create_user(db_session, email="spc@dau.ac.in")
    drive = _create_drive(
        db_session,
        owner.id,
        min_cgpa=Decimal("0"),
        max_backlogs=0,
        min_tenth_pct=Decimal("0"),
        min_twelfth_pct=Decimal("100"),
        min_grad_pct=Decimal("100"),
    )
    assert drive.version == 1

    with pytest.raises(IntegrityError):
        _create_drive(db_session, owner.id, version=0)
    db_session.rollback()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("min_cgpa", Decimal("-0.1")),
        ("min_cgpa", Decimal("10.1")),
        ("max_backlogs", -1),
        ("min_tenth_pct", Decimal("-1")),
        ("min_tenth_pct", Decimal("100.1")),
        ("min_twelfth_pct", Decimal("-1")),
        ("min_twelfth_pct", Decimal("101")),
        ("min_grad_pct", Decimal("-1")),
        ("min_grad_pct", Decimal("101")),
    ],
)
def test_drive_out_of_range_values_rejected(db_session, field: str, value):
    owner = _create_user(db_session, email="spc@dau.ac.in")
    with pytest.raises(IntegrityError):
        _create_drive(db_session, owner.id, **{field: value})
    db_session.rollback()


def test_drive_requires_valid_user_foreign_key(db_session):
    with pytest.raises(IntegrityError):
        _create_drive(db_session, owner_id=9999)
    db_session.rollback()


def test_application_unique_user_drive(db_session):
    u1 = _create_user(db_session, email="202512001@dau.ac.in")
    u2 = _create_user(db_session, email="202512002@dau.ac.in")
    d1 = _create_drive(db_session, u1.id)
    d2 = _create_drive(db_session, u1.id, company="Beta")

    db_session.add_all(
        [
            Application(user_id=u1.id, drive_id=d1.id),
            Application(user_id=u1.id, drive_id=d2.id),
            Application(user_id=u2.id, drive_id=d1.id),
        ]
    )
    db_session.commit()

    with pytest.raises(IntegrityError):
        db_session.add(Application(user_id=u1.id, drive_id=d1.id))
        db_session.commit()
    db_session.rollback()


def test_reminder_unique_triple_and_status_checks(db_session):
    user = _create_user(db_session, email="202512001@dau.ac.in")
    deadline_1 = datetime.now(timezone.utc) + timedelta(hours=12)
    deadline_2 = deadline_1 + timedelta(hours=6)
    drive = _create_drive(db_session, user.id, deadline_at=deadline_1)

    for status, dl in [
        ("pending", deadline_1),
        ("sent", deadline_2),
        ("failed", deadline_2 + timedelta(hours=1)),
    ]:
        db_session.add(
            Reminder(user_id=user.id, drive_id=drive.id, deadline_at=dl, status=status)
        )
    db_session.commit()

    # Duplicate (user_id, drive_id, deadline_at) rejected
    with pytest.raises(IntegrityError):
        db_session.add(
            Reminder(
                user_id=user.id,
                drive_id=drive.id,
                deadline_at=deadline_1,
                status="pending",
            )
        )
        db_session.commit()
    db_session.rollback()

    # Invalid status rejected
    with pytest.raises(IntegrityError):
        db_session.add(
            Reminder(
                user_id=user.id,
                drive_id=drive.id,
                deadline_at=deadline_2 + timedelta(hours=5),
                status="queued",
            )
        )
        db_session.commit()
    db_session.rollback()

    # Negative attempts rejected
    with pytest.raises(IntegrityError):
        db_session.add(
            Reminder(
                user_id=user.id,
                drive_id=drive.id,
                deadline_at=deadline_2 + timedelta(hours=6),
                status="pending",
                attempts=-1,
            )
        )
        db_session.commit()
    db_session.rollback()
