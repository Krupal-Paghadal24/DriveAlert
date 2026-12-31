from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import AuthenticatedUser, require_roles, verify_origin
from app.db import get_db
from app.eligibility import as_utc
from app.schemas import CurrentUserResponse, ProfileUpdateRequest

router = APIRouter(prefix="/profile", tags=["profile"])

UPDATABLE_PROFILE_FIELDS = frozenset(
    {"name", "cgpa", "active_backlogs", "tenth_pct", "twelfth_pct", "grad_pct"}
)


def _to_user_response(current: AuthenticatedUser) -> CurrentUserResponse:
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
        created_at=as_utc(user.created_at),
    )


@router.get("", response_model=CurrentUserResponse)
def get_own_profile(
    current: AuthenticatedUser = Depends(require_roles("student")),
) -> CurrentUserResponse:
    return _to_user_response(current)


@router.patch(
    "",
    response_model=CurrentUserResponse,
    dependencies=[Depends(verify_origin)],
)
def update_own_profile(
    payload: ProfileUpdateRequest,
    current: AuthenticatedUser = Depends(require_roles("student")),
    db: Session = Depends(get_db),
) -> CurrentUserResponse:
    user = current.user
    for field_name in payload.model_fields_set:
        if field_name in UPDATABLE_PROFILE_FIELDS:
            setattr(user, field_name, getattr(payload, field_name))

    db.add(user)
    db.commit()
    db.refresh(user)
    return _to_user_response(AuthenticatedUser(user=user, role=current.role))
