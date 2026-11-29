"""初始表结构：会员、课程、CRM 标签关联、报名。"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_init"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "acad_member",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("personalization_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_index("ix_acad_member_org", "acad_member", ["org_id"])

    op.create_table(
        "acad_course",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("category_code", sa.String(64), nullable=False),
        sa.Column("sort_weight", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("enroll_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.create_index("ix_acad_course_org_category", "acad_course", ["org_id", "category_code"])
    op.create_index("ix_acad_course_start", "acad_course", ["start_date"])

    op.create_table(
        "crm_tag_link",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("subject_kind", sa.String(16), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("dimension", sa.String(32), nullable=False),
        sa.Column("tag_id", sa.String(64), nullable=False),
        sa.Column("review_status", sa.String(16), nullable=False, server_default=sa.text("'已确认'")),
        sa.CheckConstraint("dimension IN ('industry','track','target_market','interest_topic')", name="ck_crm_tag_link_dimension"),
        sa.CheckConstraint("subject_kind IN ('member','course')", name="ck_crm_tag_link_subject_kind"),
    )
    op.create_index("ix_crm_tag_link_subject", "crm_tag_link", ["subject_kind", "subject_id", "dimension"])
    op.create_index("ix_crm_tag_link_tag", "crm_tag_link", ["tag_id"])

    op.create_table(
        "acad_enrollment",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("member_id", sa.Uuid(), sa.ForeignKey("acad_member.id"), nullable=False),
        sa.Column("course_id", sa.Uuid(), sa.ForeignKey("acad_course.id"), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default=sa.text("'registered'")),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_acad_enrollment_member", "acad_enrollment", ["member_id", "state"])
    op.create_index("ix_acad_enrollment_course", "acad_enrollment", ["course_id"])


def downgrade() -> None:
    op.drop_table("acad_enrollment")
    op.drop_table("crm_tag_link")
    op.drop_table("acad_course")
    op.drop_table("acad_member")