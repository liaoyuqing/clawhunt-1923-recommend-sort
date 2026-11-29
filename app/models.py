"""SQLAlchemy 2 ORM 模型：会员、课程、CRM 标签关联、报名。"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


DIMENSIONS = ("industry", "track", "target_market", "interest_topic")
REVIEW_CONFIRMED = "已确认"
REVIEW_PENDING = "待确认"
SUBJECT_MEMBER = "member"
SUBJECT_COURSE = "course"


class Base(DeclarativeBase):
    """所有业务表的公共基类。"""


class TimestampMixin:
    """统一审计列：id / org_id / site_id / 时间戳 / 软删除。"""

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, default=_uuid)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, default=_uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Member(TimestampMixin, Base):
    """会员：企业或联系人视角的推荐主体。"""

    __tablename__ = "acad_member"

    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    personalization_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        Index("ix_acad_member_org", "org_id"),
    )


class Course(TimestampMixin, Base):
    """课程：目录里的一门课，带类别、权重与最近课期开课日。"""

    __tablename__ = "acad_course"

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category_code: Mapped[str] = mapped_column(String(64), nullable=False)
    sort_weight: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    enroll_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        Index("ix_acad_course_org_category", "org_id", "category_code"),
        Index("ix_acad_course_start", "start_date"),
    )


class TagLink(TimestampMixin, Base):
    """CRM 标签关联：会员与课程都通过它挂同维度标签，只认已确认标签。"""

    __tablename__ = "crm_tag_link"

    subject_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    subject_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    dimension: Mapped[str] = mapped_column(String(32), nullable=False)
    tag_id: Mapped[str] = mapped_column(String(64), nullable=False)
    review_status: Mapped[str] = mapped_column(String(16), nullable=False, default=REVIEW_CONFIRMED)

    __table_args__ = (
        CheckConstraint(
            "dimension IN ('industry','track','target_market','interest_topic')",
            name="ck_crm_tag_link_dimension",
        ),
        CheckConstraint(
            "subject_kind IN ('member','course')",
            name="ck_crm_tag_link_subject_kind",
        ),
        Index("ix_crm_tag_link_subject", "subject_kind", "subject_id", "dimension"),
        Index("ix_crm_tag_link_tag", "tag_id"),
    )


class Enrollment(TimestampMixin, Base):
    """报名/学习记录：state=completed 时该课程视为会员已学完。"""

    __tablename__ = "acad_enrollment"

    member_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("acad_member.id"), nullable=False)
    course_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("acad_course.id"), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="registered")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_acad_enrollment_member", "member_id", "state"),
        Index("ix_acad_enrollment_course", "course_id"),
    )
