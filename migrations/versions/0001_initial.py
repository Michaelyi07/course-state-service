"""initial schema: courses, course_periods, course_lecturers, course_transition_audits, course_event_outbox, course_registrations

统一技术约定：业务表含 id(UUID)/org_id/site_id/created_at/created_by/updated_at/deleted_at。

Revision ID: 0001
Revises:
Create Date: 2026-11-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = pg.UUID(as_uuid=True)


def _org_columns() -> list[sa.Column]:
    return [
        sa.Column("org_id", UUID, nullable=False),
        sa.Column("site_id", UUID, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", UUID, nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "courses",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("introduction", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("sort_weight", sa.Integer(), nullable=False),
        sa.Column("submitted_by", UUID, nullable=True),
        *_org_columns(),
    )
    op.create_table(
        "course_periods",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("course_id", UUID, sa.ForeignKey("courses.id"), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        *_org_columns(),
    )
    op.create_table(
        "course_lecturers",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("course_id", UUID, sa.ForeignKey("courses.id"), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        *_org_columns(),
    )
    op.create_table(
        "course_transition_audits",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("course_id", UUID, sa.ForeignKey("courses.id"), nullable=False),
        sa.Column("operator_id", UUID, nullable=False),
        sa.Column("operator_role", sa.String(length=50), nullable=False),
        sa.Column("action", sa.String(length=50), nullable=False),
        sa.Column("from_status", sa.String(length=50), nullable=False),
        sa.Column("to_status", sa.String(length=50), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        *_org_columns(),
    )
    op.create_table(
        "course_event_outbox",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("course_id", UUID, sa.ForeignKey("courses.id"), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("payload", pg.JSONB(), nullable=False),
        *_org_columns(),
    )
    op.create_table(
        "course_registrations",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("course_id", UUID, sa.ForeignKey("courses.id"), nullable=False),
        sa.Column("period_id", UUID, sa.ForeignKey("course_periods.id"), nullable=False),
        sa.Column("member_id", UUID, nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        *_org_columns(),
    )
    op.create_index("ix_course_periods_course", "course_periods", ["course_id"])
    op.create_index("ix_course_registrations_course", "course_registrations", ["course_id"])


def downgrade() -> None:
    op.drop_table("course_registrations")
    op.drop_table("course_event_outbox")
    op.drop_table("course_transition_audits")
    op.drop_table("course_lecturers")
    op.drop_table("course_periods")
    op.drop_table("courses")
