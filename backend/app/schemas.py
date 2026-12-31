from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Any
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from app.eligibility import DriveStatus, EligibilityStatus
from app.security import Role

MAX_NAME_LENGTH = 120
MAX_COMPANY_LENGTH = 150
MAX_ROLE_TITLE_LENGTH = 150
MAX_DESCRIPTION_LENGTH = 5000
MAX_APPLY_LINK_LENGTH = 1000
MAX_BACKLOGS = 100


def _reject_bool(value: Any) -> Any:
    if isinstance(value, bool):
        raise ValueError("Boolean is not a valid number")
    return value


def _clean_single_line_text(value: Any, *, field_label: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_label} must be a string")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError(f"{field_label} must not contain control characters")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_label} must not be blank")
    if len(cleaned) > max_length:
        raise ValueError(f"{field_label} must be at most {max_length} characters")
    return cleaned


def _clean_multiline_text(value: Any, *, field_label: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_label} must be a string")
    if any((ord(ch) < 32 and ch not in "\n\r\t") or ord(ch) == 127 for ch in value):
        raise ValueError(f"{field_label} must not contain control characters")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_label} must not be blank")
    if len(cleaned) > max_length:
        raise ValueError(f"{field_label} must be at most {max_length} characters")
    return cleaned


def _validate_apply_link(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Apply link must be a string")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError("Apply link must not contain control characters")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Apply link must not be blank")
    if len(cleaned) > MAX_APPLY_LINK_LENGTH:
        raise ValueError(f"Apply link must be at most {MAX_APPLY_LINK_LENGTH} characters")
    if any(ch.isspace() for ch in cleaned) or "\\" in cleaned:
        raise ValueError("Apply link must be a valid http or https URL")
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Apply link must use http or https")
    if not parsed.netloc or not parsed.hostname:
        raise ValueError("Apply link must include a valid host")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Apply link must not include embedded credentials")
    return cleaned


def _require_iso_datetime_input(value: Any) -> Any:
    if isinstance(value, (str, datetime)):
        return value
    raise ValueError("Deadline must be an ISO-8601 timestamp with timezone")


def _require_timezone_and_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Deadline must include a timezone")
    return value.astimezone(timezone.utc)


CgpaValue = Annotated[
    Decimal,
    BeforeValidator(_reject_bool),
    Field(ge=Decimal("0"), le=Decimal("10"), max_digits=4, decimal_places=2, allow_inf_nan=False),
]
PctValue = Annotated[
    Decimal,
    BeforeValidator(_reject_bool),
    Field(ge=Decimal("0"), le=Decimal("100"), max_digits=5, decimal_places=2, allow_inf_nan=False),
]
BacklogsValue = Annotated[
    int,
    BeforeValidator(_reject_bool),
    Field(ge=0, le=MAX_BACKLOGS),
]
VersionValue = Annotated[
    int,
    BeforeValidator(_reject_bool),
    Field(ge=1),
]
AwareDeadline = Annotated[
    datetime,
    BeforeValidator(_require_iso_datetime_input),
    AfterValidator(_require_timezone_and_utc),
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RequestCodeRequest(StrictModel):
    email: str = Field(min_length=1, max_length=255)


class VerifyCodeRequest(StrictModel):
    email: str = Field(min_length=1, max_length=255)
    code: str = Field(min_length=6, max_length=6)

    @field_validator("code")
    @classmethod
    def _validate_six_digits(cls, value: str) -> str:
        if not value.isascii() or not value.isdigit():
            raise ValueError("Code must be exactly 6 digits")
        return value


class GenericMessageResponse(BaseModel):
    message: str


class CurrentUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str | None = None
    role: Role
    cgpa: Decimal | None = None
    active_backlogs: int | None = None
    tenth_pct: Decimal | None = None
    twelfth_pct: Decimal | None = None
    grad_pct: Decimal | None = None
    created_at: datetime


class ProfileUpdateRequest(StrictModel):
    name: str | None = None
    cgpa: CgpaValue | None = None
    active_backlogs: BacklogsValue | None = None
    tenth_pct: PctValue | None = None
    twelfth_pct: PctValue | None = None
    grad_pct: PctValue | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, value: Any) -> str | None:
        if value is None:
            return None
        return _clean_single_line_text(value, field_label="Name", max_length=MAX_NAME_LENGTH)


class EligibilityResponse(BaseModel):
    eligible: bool
    status: EligibilityStatus
    reasons: list[str]


class DriveCreateRequest(StrictModel):
    company: str
    role_title: str
    description: str | None = None
    apply_link: str | None = None
    deadline_at: AwareDeadline
    min_cgpa: CgpaValue | None = None
    max_backlogs: BacklogsValue | None = None
    min_tenth_pct: PctValue | None = None
    min_twelfth_pct: PctValue | None = None
    min_grad_pct: PctValue | None = None

    @field_validator("company", mode="before")
    @classmethod
    def _validate_company(cls, value: Any) -> str:
        return _clean_single_line_text(
            value, field_label="Company", max_length=MAX_COMPANY_LENGTH
        )

    @field_validator("role_title", mode="before")
    @classmethod
    def _validate_role_title(cls, value: Any) -> str:
        return _clean_single_line_text(
            value, field_label="Role title", max_length=MAX_ROLE_TITLE_LENGTH
        )

    @field_validator("description", mode="before")
    @classmethod
    def _validate_description(cls, value: Any) -> str | None:
        if value is None:
            return None
        return _clean_multiline_text(
            value, field_label="Description", max_length=MAX_DESCRIPTION_LENGTH
        )

    @field_validator("apply_link", mode="before")
    @classmethod
    def _validate_link(cls, value: Any) -> str | None:
        if value is None:
            return None
        return _validate_apply_link(value)


class DriveUpdateRequest(StrictModel):
    expected_version: VersionValue
    company: str | None = None
    role_title: str | None = None
    description: str | None = None
    apply_link: str | None = None
    deadline_at: AwareDeadline | None = None
    min_cgpa: CgpaValue | None = None
    max_backlogs: BacklogsValue | None = None
    min_tenth_pct: PctValue | None = None
    min_twelfth_pct: PctValue | None = None
    min_grad_pct: PctValue | None = None

    @field_validator("company", mode="before")
    @classmethod
    def _validate_company(cls, value: Any) -> str | None:
        if value is None:
            raise ValueError("Company cannot be null")
        return _clean_single_line_text(
            value, field_label="Company", max_length=MAX_COMPANY_LENGTH
        )

    @field_validator("role_title", mode="before")
    @classmethod
    def _validate_role_title(cls, value: Any) -> str | None:
        if value is None:
            raise ValueError("Role title cannot be null")
        return _clean_single_line_text(
            value, field_label="Role title", max_length=MAX_ROLE_TITLE_LENGTH
        )

    @field_validator("deadline_at", mode="before")
    @classmethod
    def _reject_null_deadline(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("Deadline cannot be null")
        return _require_iso_datetime_input(value)

    @field_validator("description", mode="before")
    @classmethod
    def _validate_description(cls, value: Any) -> str | None:
        if value is None:
            return None
        return _clean_multiline_text(
            value, field_label="Description", max_length=MAX_DESCRIPTION_LENGTH
        )

    @field_validator("apply_link", mode="before")
    @classmethod
    def _validate_link(cls, value: Any) -> str | None:
        if value is None:
            return None
        return _validate_apply_link(value)


class DriveCancelRequest(StrictModel):
    expected_version: VersionValue


class DriveResponse(BaseModel):
    id: int
    company: str
    role_title: str
    description: str | None = None
    apply_link: str | None = None
    deadline_at: datetime
    min_cgpa: Decimal | None = None
    max_backlogs: int | None = None
    min_tenth_pct: Decimal | None = None
    min_twelfth_pct: Decimal | None = None
    min_grad_pct: Decimal | None = None
    cancelled_at: datetime | None = None
    status: DriveStatus
    version: int
    updated_at: datetime
    applied: bool | None = None
    applied_at: datetime | None = None
    eligibility: EligibilityResponse | None = None


class OverviewStudentItem(BaseModel):
    name: str | None = None
    email: str


class DriveOverviewItem(BaseModel):
    drive_id: int
    company: str
    role_title: str
    deadline_at: datetime
    status: DriveStatus
    total_approved_students: int
    eligible_count: int
    ineligible_count: int
    incomplete_profile_count: int
    applied_count: int
    not_applied_count: int
    eligible_students: list[OverviewStudentItem]
    applied_students: list[OverviewStudentItem]
    not_applied_students: list[OverviewStudentItem]
    incomplete_profile_students: list[OverviewStudentItem]


class DriveOverviewResponse(BaseModel):
    uses_wildcard_student_list: bool = False
    items: list[DriveOverviewItem]


class ApplicationResponse(BaseModel):
    drive_id: int
    applied: bool
    applied_at: datetime | None = None


class ApplicationListItem(BaseModel):
    drive_id: int
    company: str
    role_title: str
    deadline_at: datetime
    status: DriveStatus
    applied_at: datetime
