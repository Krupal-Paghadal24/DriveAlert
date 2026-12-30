"""Initial DriveAlert schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-30 00:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=True),
        sa.Column("cgpa", sa.Numeric(precision=4, scale=2), nullable=True),
        sa.Column("active_backlogs", sa.Integer(), nullable=True),
        sa.Column("tenth_pct", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("twelfth_pct", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("grad_pct", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "email = lower(trim(email)) AND length(email) > 0",
            name="ck_users_email_normalized",
        ),
        sa.CheckConstraint(
            "cgpa IS NULL OR (cgpa >= 0 AND cgpa <= 10)",
            name="ck_users_cgpa_range",
        ),
        sa.CheckConstraint(
            "active_backlogs IS NULL OR active_backlogs >= 0",
            name="ck_users_active_backlogs_non_negative",
        ),
        sa.CheckConstraint(
            "tenth_pct IS NULL OR (tenth_pct >= 0 AND tenth_pct <= 100)",
            name="ck_users_tenth_pct_range",
        ),
        sa.CheckConstraint(
            "twelfth_pct IS NULL OR (twelfth_pct >= 0 AND twelfth_pct <= 100)",
            name="ck_users_twelfth_pct_range",
        ),
        sa.CheckConstraint(
            "grad_pct IS NULL OR (grad_pct >= 0 AND grad_pct <= 100)",
            name="ck_users_grad_pct_range",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )

    op.create_table(
        "login_codes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("code_hash", sa.String(length=255), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "email = lower(trim(email)) AND length(email) > 0",
            name="ck_login_codes_email_normalized",
        ),
        sa.CheckConstraint(
            "attempts >= 0",
            name="ck_login_codes_attempts_non_negative",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_login_codes"),
    )
    op.create_index(
        "ix_login_codes_email_expires_at",
        "login_codes",
        ["email", "expires_at"],
        unique=False,
    )

    op.create_table(
        "drives",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company", sa.String(length=150), nullable=False),
        sa.Column("role_title", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("apply_link", sa.String(length=1000), nullable=True),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("min_cgpa", sa.Numeric(precision=4, scale=2), nullable=True),
        sa.Column("max_backlogs", sa.Integer(), nullable=True),
        sa.Column("min_tenth_pct", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("min_twelfth_pct", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("min_grad_pct", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.Integer(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "min_cgpa IS NULL OR (min_cgpa >= 0 AND min_cgpa <= 10)",
            name="ck_drives_min_cgpa_range",
        ),
        sa.CheckConstraint(
            "max_backlogs IS NULL OR max_backlogs >= 0",
            name="ck_drives_max_backlogs_non_negative",
        ),
        sa.CheckConstraint(
            "min_tenth_pct IS NULL OR (min_tenth_pct >= 0 AND min_tenth_pct <= 100)",
            name="ck_drives_min_tenth_pct_range",
        ),
        sa.CheckConstraint(
            "min_twelfth_pct IS NULL OR (min_twelfth_pct >= 0 AND min_twelfth_pct <= 100)",
            name="ck_drives_min_twelfth_pct_range",
        ),
        sa.CheckConstraint(
            "min_grad_pct IS NULL OR (min_grad_pct >= 0 AND min_grad_pct <= 100)",
            name="ck_drives_min_grad_pct_range",
        ),
        sa.CheckConstraint("version >= 1", name="ck_drives_version_positive"),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_drives_created_by_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name="fk_drives_updated_by_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_drives"),
    )
    op.create_index("ix_drives_deadline_at", "drives", ["deadline_at"], unique=False)

    op.create_table(
        "applications",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("drive_id", sa.Integer(), nullable=False),
        sa.Column(
            "applied_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["drive_id"],
            ["drives.id"],
            name="fk_applications_drive_id_drives",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_applications_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_applications"),
        sa.UniqueConstraint("user_id", "drive_id", name="uq_applications_user_id_drive_id"),
    )

    op.create_table(
        "reminders",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("drive_id", sa.Integer(), nullable=False),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'sent', 'failed')",
            name="ck_reminders_status_valid",
        ),
        sa.CheckConstraint(
            "attempts >= 0",
            name="ck_reminders_attempts_non_negative",
        ),
        sa.ForeignKeyConstraint(
            ["drive_id"],
            ["drives.id"],
            name="fk_reminders_drive_id_drives",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_reminders_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_reminders"),
        sa.UniqueConstraint(
            "user_id",
            "drive_id",
            "deadline_at",
            name="uq_reminders_user_id_drive_id_deadline_at",
        ),
    )
    op.create_index(
        "ix_reminders_status_deadline_at",
        "reminders",
        ["status", "deadline_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_reminders_status_deadline_at", table_name="reminders")
    op.drop_table("reminders")
    op.drop_table("applications")
    op.drop_index("ix_drives_deadline_at", table_name="drives")
    op.drop_table("drives")
    op.drop_index("ix_login_codes_email_expires_at", table_name="login_codes")
    op.drop_table("login_codes")
    op.drop_table("users")
