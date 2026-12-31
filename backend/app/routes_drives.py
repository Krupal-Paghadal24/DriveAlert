from __future__ import annotations

import threading
from contextlib import contextmanager
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.auth import AuthenticatedUser, get_current_user, require_roles, verify_origin
from app.config import Settings
from app.db import get_db
from app.eligibility import as_utc, derive_drive_status, evaluate_eligibility
from app.models import Application, Drive, User, utcnow
from app.schemas import (
    ApplicationListItem,
    ApplicationResponse,
    DriveCancelRequest,
    DriveCreateRequest,
    DriveOverviewItem,
    DriveOverviewResponse,
    DriveResponse,
    DriveUpdateRequest,
    EligibilityResponse,
    OverviewStudentItem,
)
from app.security import Role, derive_role

router = APIRouter(tags=["drives"])

UPDATABLE_DRIVE_FIELDS = frozenset(
    {
        "company",
        "role_title",
        "description",
        "apply_link",
        "deadline_at",
        "min_cgpa",
        "max_backlogs",
        "min_tenth_pct",
        "min_twelfth_pct",
        "min_grad_pct",
    }
)

# SQLite serializes file-level writers imperfectly across threads in tests; guard
# atomic write sections in-process when running on SQLite.
_SQLITE_WRITE_LOCK = threading.Lock()


def _is_postgresql(db: Session) -> bool:
    return db.get_bind().dialect.name == "postgresql"


@contextmanager
def _write_guard(db: Session):
    if _is_postgresql(db):
        yield
    else:
        with _SQLITE_WRITE_LOCK:
            yield


def _build_drive_response(
    drive: Drive,
    user: User,
    role: Role,
    applied_at: datetime | None,
    now: datetime,
) -> DriveResponse:
    if role == "student":
        eligibility = evaluate_eligibility(user, drive)
        applied_value: bool | None = applied_at is not None
        applied_at_value: datetime | None = as_utc(applied_at) if applied_at is not None else None
        eligibility_value: EligibilityResponse | None = EligibilityResponse(
            eligible=eligibility.eligible,
            status=eligibility.status,
            reasons=eligibility.reasons,
        )
    else:
        applied_value = None
        applied_at_value = None
        eligibility_value = None

    return DriveResponse(
        id=drive.id,
        company=drive.company,
        role_title=drive.role_title,
        description=drive.description,
        apply_link=drive.apply_link,
        deadline_at=as_utc(drive.deadline_at),
        min_cgpa=drive.min_cgpa,
        max_backlogs=drive.max_backlogs,
        min_tenth_pct=drive.min_tenth_pct,
        min_twelfth_pct=drive.min_twelfth_pct,
        min_grad_pct=drive.min_grad_pct,
        cancelled_at=as_utc(drive.cancelled_at) if drive.cancelled_at is not None else None,
        status=derive_drive_status(drive, now),
        version=drive.version,
        updated_at=as_utc(drive.updated_at),
        applied=applied_value,
        applied_at=applied_at_value,
        eligibility=eligibility_value,
    )


def _get_own_applied_at(db: Session, user_id: int, drive_id: int) -> datetime | None:
    return db.execute(
        select(Application.applied_at).where(
            Application.user_id == user_id,
            Application.drive_id == drive_id,
        )
    ).scalar_one_or_none()


@router.get("/drives", response_model=list[DriveResponse])
def list_drives(
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DriveResponse]:
    now = utcnow()
    drives = db.execute(
        select(Drive).order_by(Drive.deadline_at.asc(), Drive.id.asc())
    ).scalars().all()
    applied_map: dict[int, datetime] = {}
    if current.role == "student":
        applied_rows = db.execute(
            select(Application.drive_id, Application.applied_at).where(
                Application.user_id == current.user.id
            )
        ).all()
        applied_map = {row.drive_id: row.applied_at for row in applied_rows}
    return [
        _build_drive_response(drive, current.user, current.role, applied_map.get(drive.id), now)
        for drive in drives
    ]


@router.get("/drives/overview", response_model=DriveOverviewResponse)
def drives_overview(
    request: Request,
    _current: AuthenticatedUser = Depends(require_roles("spc", "admin")),
    db: Session = Depends(get_db),
) -> DriveOverviewResponse:
    settings: Settings = request.app.state.settings
    now = utcnow()

    drives = db.execute(
        select(Drive).order_by(Drive.deadline_at.asc(), Drive.id.asc())
    ).scalars().all()
    users = db.execute(select(User).order_by(User.id.asc())).scalars().all()
    user_by_email = {u.email: u for u in users}

    if settings.allow_any_student_matching_regex:
        approved_emails = sorted(
            u.email for u in users if derive_role(u.email, settings) == "student"
        )
    else:
        approved_emails = sorted(
            email
            for email in settings.approved_student_emails
            if derive_role(email, settings) == "student"
        )

    applied_pairs = set(db.execute(select(Application.user_id, Application.drive_id)).all())

    # Build a lightweight list of (email, user_or_empty_virtual_user, user_id_or_none)
    student_entries: list[tuple[str, User, int | None]] = []
    for email in approved_emails:
        existing_user = user_by_email.get(email)
        if existing_user is not None:
            student_entries.append((email, existing_user, existing_user.id))
        else:
            student_entries.append((email, User(email=email), None))

    items: list[DriveOverviewItem] = []
    for drive in drives:
        eligible_students: list[OverviewStudentItem] = []
        applied_students: list[OverviewStudentItem] = []
        not_applied_students: list[OverviewStudentItem] = []
        incomplete_profile_students: list[OverviewStudentItem] = []
        ineligible_count = 0

        for email, user_obj, user_id in student_entries:
            student_item = OverviewStudentItem(name=user_obj.name, email=email)
            has_applied = user_id is not None and (user_id, drive.id) in applied_pairs
            if has_applied:
                applied_students.append(student_item)
            else:
                not_applied_students.append(student_item)

            eligibility = evaluate_eligibility(user_obj, drive)
            if eligibility.status == "eligible":
                eligible_students.append(student_item)
            elif eligibility.status == "incomplete_profile":
                incomplete_profile_students.append(student_item)
            else:
                ineligible_count += 1

        items.append(
            DriveOverviewItem(
                drive_id=drive.id,
                company=drive.company,
                role_title=drive.role_title,
                deadline_at=as_utc(drive.deadline_at),
                status=derive_drive_status(drive, now),
                total_approved_students=len(student_entries),
                eligible_count=len(eligible_students),
                ineligible_count=ineligible_count,
                incomplete_profile_count=len(incomplete_profile_students),
                applied_count=len(applied_students),
                not_applied_count=len(not_applied_students),
                eligible_students=eligible_students,
                applied_students=applied_students,
                not_applied_students=not_applied_students,
                incomplete_profile_students=incomplete_profile_students,
            )
        )

    return DriveOverviewResponse(
        uses_wildcard_student_list=settings.allow_any_student_matching_regex,
        items=items,
    )


@router.get("/drives/{drive_id}", response_model=DriveResponse)
def get_drive(
    drive_id: int,
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DriveResponse:
    drive = db.get(Drive, drive_id)
    if drive is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Drive not found")
    applied_at = (
        _get_own_applied_at(db, current.user.id, drive.id)
        if current.role == "student"
        else None
    )
    return _build_drive_response(drive, current.user, current.role, applied_at, utcnow())


@router.post(
    "/drives",
    response_model=DriveResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_origin)],
)
def create_drive(
    payload: DriveCreateRequest,
    current: AuthenticatedUser = Depends(require_roles("spc", "admin")),
    db: Session = Depends(get_db),
) -> DriveResponse:
    now = utcnow()
    deadline_utc = as_utc(payload.deadline_at)
    if deadline_utc <= now:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Deadline must be in the future",
        )

    drive = Drive(
        company=payload.company,
        role_title=payload.role_title,
        description=payload.description,
        apply_link=payload.apply_link,
        deadline_at=deadline_utc,
        min_cgpa=payload.min_cgpa,
        max_backlogs=payload.max_backlogs,
        min_tenth_pct=payload.min_tenth_pct,
        min_twelfth_pct=payload.min_twelfth_pct,
        min_grad_pct=payload.min_grad_pct,
        cancelled_at=None,
        version=1,
        created_by=current.user.id,
        updated_by=current.user.id,
        updated_at=now,
    )
    with _write_guard(db):
        db.add(drive)
        db.commit()
        db.refresh(drive)

    return _build_drive_response(drive, current.user, current.role, None, now)


@router.patch(
    "/drives/{drive_id}",
    response_model=DriveResponse,
    dependencies=[Depends(verify_origin)],
)
def update_drive(
    drive_id: int,
    payload: DriveUpdateRequest,
    current: AuthenticatedUser = Depends(require_roles("spc", "admin")),
    db: Session = Depends(get_db),
) -> DriveResponse:
    now = utcnow()
    updates = {
        field_name: getattr(payload, field_name)
        for field_name in payload.model_fields_set
        if field_name in UPDATABLE_DRIVE_FIELDS
    }
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Provide at least one field to update",
        )

    if "deadline_at" in updates:
        deadline_utc = as_utc(updates["deadline_at"])
        if deadline_utc <= now:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Deadline must be in the future",
            )
        updates["deadline_at"] = deadline_utc

    with _write_guard(db):
        result = db.execute(
            update(Drive)
            .where(
                Drive.id == drive_id,
                Drive.version == payload.expected_version,
                Drive.cancelled_at.is_(None),
            )
            .values(
                **updates,
                version=Drive.version + 1,
                updated_by=current.user.id,
                updated_at=now,
            )
        )
        if result.rowcount != 1:
            db.rollback()
            existing = db.get(Drive, drive_id)
            if existing is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Drive not found"
                )
            if existing.cancelled_at is not None and existing.version == payload.expected_version:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Cancelled drives cannot be edited",
                )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Drive has been modified by another user. Please refresh and try again.",
            )

        db.commit()
        drive = db.get(Drive, drive_id)
        db.refresh(drive)

    applied_at = (
        _get_own_applied_at(db, current.user.id, drive_id)
        if current.role == "student"
        else None
    )
    return _build_drive_response(drive, current.user, current.role, applied_at, now)


@router.post(
    "/drives/{drive_id}/cancel",
    response_model=DriveResponse,
    dependencies=[Depends(verify_origin)],
)
def cancel_drive(
    drive_id: int,
    payload: DriveCancelRequest,
    current: AuthenticatedUser = Depends(require_roles("spc", "admin")),
    db: Session = Depends(get_db),
) -> DriveResponse:
    now = utcnow()
    with _write_guard(db):
        result = db.execute(
            update(Drive)
            .where(
                Drive.id == drive_id,
                Drive.version == payload.expected_version,
                Drive.cancelled_at.is_(None),
            )
            .values(
                cancelled_at=now,
                version=Drive.version + 1,
                updated_by=current.user.id,
                updated_at=now,
            )
        )
        if result.rowcount != 1:
            db.rollback()
            existing = db.get(Drive, drive_id)
            if existing is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Drive not found"
                )
            if existing.cancelled_at is not None and existing.version == payload.expected_version:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Drive is already cancelled",
                )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Drive has been modified by another user. Please refresh and try again.",
            )

        db.commit()
        drive = db.get(Drive, drive_id)
        db.refresh(drive)

    applied_at = (
        _get_own_applied_at(db, current.user.id, drive_id)
        if current.role == "student"
        else None
    )
    return _build_drive_response(drive, current.user, current.role, applied_at, now)


@router.post(
    "/drives/{drive_id}/apply",
    response_model=ApplicationResponse,
    dependencies=[Depends(verify_origin)],
)
def mark_applied(
    drive_id: int,
    current: AuthenticatedUser = Depends(require_roles("student")),
    db: Session = Depends(get_db),
) -> ApplicationResponse:
    now = utcnow()
    with _write_guard(db):
        drive = db.get(Drive, drive_id)
        if drive is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Drive not found")

        existing_applied_at = _get_own_applied_at(db, current.user.id, drive_id)
        if existing_applied_at is not None:
            return ApplicationResponse(
                drive_id=drive_id,
                applied=True,
                applied_at=as_utc(existing_applied_at),
            )

        if drive.cancelled_at is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot mark applied to a cancelled drive",
            )

        insert_fn = pg_insert if _is_postgresql(db) else sqlite_insert
        stmt = (
            insert_fn(Application)
            .values(user_id=current.user.id, drive_id=drive_id, applied_at=now)
            .on_conflict_do_nothing(index_elements=["user_id", "drive_id"])
        )
        db.execute(stmt)
        db.commit()

        applied_at = _get_own_applied_at(db, current.user.id, drive_id)

    return ApplicationResponse(
        drive_id=drive_id,
        applied=True,
        applied_at=as_utc(applied_at) if applied_at is not None else now,
    )


@router.delete(
    "/drives/{drive_id}/apply",
    response_model=ApplicationResponse,
    dependencies=[Depends(verify_origin)],
)
def unmark_applied(
    drive_id: int,
    current: AuthenticatedUser = Depends(require_roles("student")),
    db: Session = Depends(get_db),
) -> ApplicationResponse:
    with _write_guard(db):
        drive = db.get(Drive, drive_id)
        if drive is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Drive not found")

        db.execute(
            delete(Application).where(
                Application.user_id == current.user.id,
                Application.drive_id == drive_id,
            )
        )
        db.commit()

    return ApplicationResponse(drive_id=drive_id, applied=False, applied_at=None)


@router.get("/applications", response_model=list[ApplicationListItem])
def list_own_applications(
    current: AuthenticatedUser = Depends(require_roles("student")),
    db: Session = Depends(get_db),
) -> list[ApplicationListItem]:
    now = utcnow()
    rows = db.execute(
        select(Application, Drive)
        .join(Drive, Application.drive_id == Drive.id)
        .where(Application.user_id == current.user.id)
        .order_by(Application.applied_at.desc(), Application.id.desc())
    ).all()
    return [
        ApplicationListItem(
            drive_id=drive.id,
            company=drive.company,
            role_title=drive.role_title,
            deadline_at=as_utc(drive.deadline_at),
            status=derive_drive_status(drive, now),
            applied_at=as_utc(application.applied_at),
        )
        for application, drive in rows
    ]
