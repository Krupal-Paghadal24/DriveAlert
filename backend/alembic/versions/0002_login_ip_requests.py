"""add login_ip_requests table

Revision ID: 0002_login_ip_requests
Revises: 0001_initial_schema
Create Date: 2026-12-30 23:59:00.000000

"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_login_ip_requests"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "login_ip_requests",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ip_address", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_login_ip_requests")),
    )
    op.create_index(
        "ix_login_ip_requests_ip_created_at",
        "login_ip_requests",
        ["ip_address", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_login_ip_requests_ip_created_at", table_name="login_ip_requests")
    op.drop_table("login_ip_requests")
