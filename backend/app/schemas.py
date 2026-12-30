from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.security import Role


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
